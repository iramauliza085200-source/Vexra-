//  vexra_v31_gateway.go v26 — gerbang Go di depan Python.
//  Build: go build -o vexra_v31_gateway vexra_v31_gateway.go
//  Env: WHATSAPP_APP_SECRET (wajib), UPSTREAM (http://127.0.0.1:8000), LISTEN (:8080), RATE (600/menit/IP), BURST (=RATE/10),
// 
// 	TRUSTED_PROXY=1 (pakai hop paling kanan X-Forwarded-For, mis. di belakang Cloudflare/nginx), MAXBODY (12582912)
// 
//  Hanya /webhook/whatsapp (GET/POST), /webhook/telegram (POST; rahasia header diperiksa Python), /health, /verify (GET) yang lewat; /admin/* tidak pernah terekspos.
package main

import (
	"bytes"
	"context"
	"crypto/hmac"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"hash/fnv"
	"io"
	"log"
	"math"
	"net"
	"net/http"
	"net/http/httputil"
	"net/url"
	"os"
	"os/signal"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"
)

type tb struct {
	tok      float64
	t        time.Time
	bad      int
	badT     time.Time
	banUntil time.Time
}
type shard struct {
	mu sync.Mutex
	m  map[string]*tb
}

var shards [16]shard

func sh(ip string) *shard {
	h := fnv.New32a()
	h.Write([]byte(ip))
	return &shards[h.Sum32()%16]
}

func env(k, d string) string {
	if v := os.Getenv(k); v != "" {
		return v
	}
	return d
}

func envInt(k string, d int) int {
	n, err := strconv.Atoi(env(k, ""))
	if err != nil || n <= 0 {
		return d
	}
	return n
}

//  token bucket (tanpa lonjakan 2x di batas jendela seperti jendela tetap) + larangan sementara
func allow(ip string, perMin, burst float64) bool {
	s := sh(ip)
	s.mu.Lock()
	defer s.mu.Unlock()
	now := time.Now()
	b := s.m[ip]
	if b == nil {
		if len(s.m) > 5000 {
			for k, x := range s.m {
				if now.Sub(x.t) > 10*time.Minute && now.After(x.banUntil) {
					delete(s.m, k)
				}
			}
		}
		b = &tb{tok: burst, t: now}
		s.m[ip] = b
	}
	if now.Before(b.banUntil) {
		return false
	}
	b.tok = math.Min(burst, b.tok+now.Sub(b.t).Seconds()*perMin/60)
	b.t = now
	if b.tok < 1 {
		return false
	}
	b.tok--
	return true
}

//  5 tanda tangan salah dalam 5 menit -> IP dilarang 15 menit
func strike(ip string) {
	s := sh(ip)
	s.mu.Lock()
	defer s.mu.Unlock()
	now := time.Now()
	b := s.m[ip]
	if b == nil {
		b = &tb{t: now}
		s.m[ip] = b
	}
	if now.Sub(b.badT) > 5*time.Minute {
		b.bad = 0
	}
	b.bad++
	b.badT = now
	if b.bad >= 5 {
		b.banUntil = now.Add(15 * time.Minute)
		log.Printf("IP %s dilarang 15 menit (tanda tangan palsu berulang)", ip)
	}
}

//  cegah pemutaran ulang: isi body yang sama persis dalam 10 menit tidak diteruskan dua kali
var (
	rmu  sync.Mutex
	seen = map[[32]byte]time.Time{}
)

const replayTTL = 10 * time.Minute

func replayMark(sum [32]byte) bool {
	rmu.Lock()
	defer rmu.Unlock()
	now := time.Now()
	if len(seen) > 100000 {
		for k, t := range seen {
			if now.Sub(t) > replayTTL {
				delete(seen, k)
			}
		}
	}
	if t, ok := seen[sum]; ok && now.Sub(t) < replayTTL {
		return true
	}
	seen[sum] = now
	return false
}
func replayUnmark(sum [32]byte) { rmu.Lock(); delete(seen, sum); rmu.Unlock() }

type sw struct {
	http.ResponseWriter
	code int
}

func (w *sw) WriteHeader(c int) { w.code = c; w.ResponseWriter.WriteHeader(c) }

func clientIP(r *http.Request, trusted bool) string {
	if trusted {
		if x := r.Header.Get("X-Forwarded-For"); x != "" {
			p := strings.Split(x, ",")
			if ip := strings.TrimSpace(p[len(p)-1]); net.ParseIP(ip) != nil {
				return ip
			}
		}
	}
	ip, _, _ := net.SplitHostPort(r.RemoteAddr)
	return ip
}

func main() {
	secret := []byte(os.Getenv("WHATSAPP_APP_SECRET"))
	if len(secret) == 0 {
		log.Fatal("WHATSAPP_APP_SECRET wajib diset")
	}
	up, err := url.Parse(env("UPSTREAM", "http://127.0.0.1:8000"))
	if err != nil {
		log.Fatal(err)
	}
	rate := float64(envInt("RATE", 600))
	burst := float64(envInt("BURST", int(rate/10)+1))
	maxBody := int64(envInt("MAXBODY", 12<<20))
	trusted := os.Getenv("TRUSTED_PROXY") == "1"
	for i := range shards {
		shards[i].m = map[string]*tb{}
	}
	proxy := httputil.NewSingleHostReverseProxy(up)
	proxy.Transport = &http.Transport{ResponseHeaderTimeout: 25 * time.Second, MaxIdleConnsPerHost: 64, IdleConnTimeout: 60 * time.Second}
	proxy.ErrorHandler = func(w http.ResponseWriter, r *http.Request, e error) {
		log.Printf("upstream gagal: %v", e)
		http.Error(w, "upstream tidak tersedia", http.StatusBadGateway)
	}
	guard := func(methods string, sign bool) http.Handler {
		return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			if !strings.Contains(methods, r.Method) {
				http.Error(w, "metode tidak diizinkan", http.StatusMethodNotAllowed)
				return
			}
			ip := clientIP(r, trusted)
			if !allow(ip, rate, burst) {
				w.Header().Set("Retry-After", "30")
				http.Error(w, "terlalu banyak permintaan", http.StatusTooManyRequests)
				return
			}
			r.Header.Del("X-Forwarded-For") // jangan percaya klien; proxy menulis ulang sendiri
			r.Header.Del("X-Admin-Key")
			if len(r.URL.RawQuery) > 2048 {
				http.Error(w, "query terlalu panjang", http.StatusRequestURITooLong)
				return
			}
			if r.Method == http.MethodPost && !sign {
				batas := int64(1 << 20) // v26: rute tanpa tanda tangan Meta juga dibatasi
				if r.URL.Path == "/bank/camt053" {
					batas = 2_000_000 // sama dengan batas di Python
				}
				r.Body = http.MaxBytesReader(w, r.Body, batas)
			}
			var sum [32]byte
			marked := false
			if sign && r.Method == http.MethodPost {
				body, err := io.ReadAll(http.MaxBytesReader(w, r.Body, maxBody))
				if err != nil {
					var mbe *http.MaxBytesError
					if errors.As(err, &mbe) {
						http.Error(w, "terlalu besar", http.StatusRequestEntityTooLarge)
					} else {
						http.Error(w, "body tidak terbaca", http.StatusBadRequest)
					}
					return
				}
				got := r.Header.Get("X-Hub-Signature-256")
				m := hmac.New(sha256.New, secret)
				m.Write(body)
				want := "sha256=" + hex.EncodeToString(m.Sum(nil))
				if len(got) != len(want) || !hmac.Equal([]byte(want), []byte(got)) {
					strike(ip)
					log.Printf("tanda tangan ditolak dari %s: periksa WHATSAPP_APP_SECRET (App Secret, bukan token)", ip)
					http.Error(w, "tanda tangan tidak sah", http.StatusUnauthorized)
					return
				}
				sum = sha256.Sum256(body)
				if replayMark(sum) {
					w.Header().Set("Content-Type", "application/json")
					w.Write([]byte(`{"status":"dup"}`)) // 200 supaya Meta berhenti mengulang
					return
				}
				marked = true
				r.Body, r.ContentLength = io.NopCloser(bytes.NewReader(body)), int64(len(body))
			}
			rw := &sw{ResponseWriter: w, code: 200}
			proxy.ServeHTTP(rw, r)
			if marked && rw.code >= 500 {
				replayUnmark(sum) // engine gagal: izinkan retry sah dari Meta
			}
		})
	}
	mux := http.NewServeMux()
	mux.Handle("/webhook/whatsapp", guard("GET POST", true))
	mux.Handle("/webhook/telegram", guard("POST", false)) // Telegram tidak memakai HMAC Meta: Python memeriksa X-Telegram-Bot-Api-Secret-Token
	mux.Handle("/webhook/billplz", guard("POST", false)) // X Signature diperiksa Python
	mux.Handle("/webhook/creem", guard("POST", false))   // creem-signature diperiksa Python
	mux.Handle("/bank/camt053", guard("POST", false))
	for _, p := range []string{"/pricing", "/terms", "/privacy", "/refund", "/aup"} {
		mux.Handle(p, guard("GET", false))
	}
	mux.Handle("/health", guard("GET", false))
	mux.Handle("/verify", guard("GET", false))
	mux.Handle("/bank/in", guard("POST", false)) // mutasi bank: Python memverifikasi HMAC sendiri
	mux.Handle("/hub/in/", guard("POST", false)) // konektor platform lain: Python memverifikasi tanda tangan HMAC + anti-replay sendiri
	addr := env("LISTEN", ":8080")
	srv := &http.Server{Addr: addr, Handler: mux, ReadHeaderTimeout: 10 * time.Second, ReadTimeout: 30 * time.Second,
		WriteTimeout: 40 * time.Second, IdleTimeout: 60 * time.Second, MaxHeaderBytes: 32 << 10}
	go func() {
		c := make(chan os.Signal, 1)
		signal.Notify(c, syscall.SIGINT, syscall.SIGTERM)
		<-c
		ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
		defer cancel()
		srv.Shutdown(ctx)
	}()
	log.Printf("gerbang Vexra v26 di %s -> %s (rate %.0f/menit, burst %.0f)", addr, up, rate, burst)
	if err := srv.ListenAndServe(); err != nil && !errors.Is(err, http.ErrServerClosed) {
		log.Fatal(err)
	}
}

