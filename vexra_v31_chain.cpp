//  vexra_v31_chain.cpp — verifikator rantai audit Vexra (HMAC-SHA256), C++17 tanpa dependensi
//  Build : g++ -O2 -std=c++17 vexra_v31_chain.cpp -o vexra_v31_chain
//  Pakai : RECEIPT_HMAC_KEY=... ./vexra_v31_chain audit_chain.tsv [--head <hash_terakhir>] [--count N] [--json]
//          (kunci via env supaya tidak bocor di daftar proses; --key K masih boleh untuk uji)
//  Jangkar: simpan "jumlah hash_terakhir" di tempat LAIN (ponsel admin/mesin lain). Tanpa jangkar, pemotongan ekor rantai tidak terdeteksi:
//          awk -F'\t' 'END{print NR, $2}' audit_chain.tsv
//  Kode keluar: 0 utuh, 1 rusak/terpotong, 2 salah pakai
# include <cstdint>
# include <cstdio>
# include <cstdlib>
# include <cstring>
# include <fstream>
# include <iostream>
# include <string>
using std::string;
struct Sha { uint32_t h[8]; uint64_t n; uint8_t b[64]; size_t k;
  static uint32_t R(uint32_t x, int c) { return (x >> c) | (x << (32 - c)); }
  Sha() { reset(); }
  void reset() { static const uint32_t i[8] = {0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19}; memcpy(h, i, 32); n = 0; k = 0; }
  void blk() {
    static const uint32_t K[64] = {0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2};
    uint32_t w[64], a[8];
    for (int i = 0; i < 16; i++) w[i] = ((uint32_t)b[4*i] << 24) | ((uint32_t)b[4*i+1] << 16) | ((uint32_t)b[4*i+2] << 8) | (uint32_t)b[4*i+3];  // FIX: int bertanda -> geser 24 bit = perilaku tak terdefinisi
    for (int i = 16; i < 64; i++) w[i] = (R(w[i-2],17) ^ R(w[i-2],19) ^ (w[i-2] >> 10)) + w[i-7] + (R(w[i-15],7) ^ R(w[i-15],18) ^ (w[i-15] >> 3)) + w[i-16];
    memcpy(a, h, 32);
    for (int i = 0; i < 64; i++) {
      uint32_t t1 = a[7] + (R(a[4],6) ^ R(a[4],11) ^ R(a[4],25)) + ((a[4] & a[5]) ^ (~a[4] & a[6])) + K[i] + w[i];
      uint32_t t2 = (R(a[0],2) ^ R(a[0],13) ^ R(a[0],22)) + ((a[0] & a[1]) ^ (a[0] & a[2]) ^ (a[1] & a[2]));
      memmove(a + 1, a, 28); a[4] += t1; a[0] = t1 + t2; }
    for (int i = 0; i < 8; i++) h[i] += a[i]; }
  void add(const uint8_t* p, size_t l) { for (size_t i = 0; i < l; i++) { b[k++] = p[i]; if (k == 64) { blk(); k = 0; } } n += l; }
  void fin(uint8_t* o) { uint64_t bits = n * 8; uint8_t x = 0x80; add(&x, 1); x = 0; while (k != 56) add(&x, 1); for (int i = 7; i >= 0; i--) { uint8_t c = (uint8_t)(bits >> (8 * i)); add(&c, 1); }
    for (int i = 0; i < 8; i++) { o[4*i] = h[i] >> 24; o[4*i+1] = h[i] >> 16; o[4*i+2] = h[i] >> 8; o[4*i+3] = h[i]; } } };
static string hmac_hex(const string& key, const string& msg) {
  uint8_t k[64] = {0}, ip[64], op[64], d[32]; Sha s;
  if (key.size() > 64) { s.add((const uint8_t*)key.data(), key.size()); s.fin(k); s.reset(); } else memcpy(k, key.data(), key.size());
  for (int i = 0; i < 64; i++) { ip[i] = k[i] ^ 0x36; op[i] = k[i] ^ 0x5c; }
  s.add(ip, 64); s.add((const uint8_t*)msg.data(), msg.size()); s.fin(d); s.reset(); s.add(op, 64); s.add(d, 32); s.fin(d);
  char hx[65]; for (int i = 0; i < 32; i++) snprintf(hx + 2 * i, 3, "%02x", d[i]); return string(hx, 64); }
static bool ct_eq(const string& a, const string& b) { unsigned char r = a.size() != b.size(); for (size_t i = 0; i < a.size() && i < b.size(); i++) r |= a[i] ^ b[i]; return r == 0; }
static bool hex64(const string& s) { if (s.size() != 64) return false; for (char c : s) if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) return false; return true; }
static int out(bool js, bool ok, long n, const string& why, long line) {
  if (js) std::cout << "{\"ok\":" << (ok ? "true" : "false") << ",\"baris\":" << n << ",\"gagal_di\":" << line << ",\"sebab\":\"" << why << "\"}\n";
  else if (ok) std::cout << "UTUH " << n << " baris\n"; else std::cout << "RUSAK baris " << line << ": " << why << "\n";
  return ok ? 0 : 1; }
int main(int c, char** v) {
  string key, file, head; long want = -1; bool js = false;
  if (const char* e = getenv("RECEIPT_HMAC_KEY")) key = e;
  for (int i = 1; i < c; i++) { string a = v[i];
    if (a == "--key" && i + 1 < c) key = v[++i]; else if (a == "--head" && i + 1 < c) head = v[++i];
    else if (a == "--count" && i + 1 < c) want = atol(v[++i]); else if (a == "--json") js = true; else file = a; }
  if (key.empty() || file.empty()) { std::cerr << "pakai: RECEIPT_HMAC_KEY=... vexra_chain berkas.tsv [--head H] [--count N] [--json]\n"; return 2; }
  std::ifstream f(file, std::ios::binary); if (!f) { std::cerr << "berkas tidak bisa dibuka\n"; return 2; }
  string ln, prev; long n = 0, no = 0;
  while (std::getline(f, ln)) { no++;
    if (!ln.empty() && ln.back() == '\r') ln.pop_back();      // FIX: berkas dari Windows/WhatsApp membawa CR -> dulu semua baris dianggap rusak
    if (ln.empty()) continue;
    size_t a = ln.find('\t'), b = a == string::npos ? a : ln.find('\t', a + 1);
    if (b == string::npos) return out(js, false, n, "format", no);
    string p = ln.substr(0, a), h = ln.substr(a + 1, b - a - 1), row = ln.substr(b + 1);
    if (!(p.empty() || hex64(p)) || !hex64(h)) return out(js, false, n, "format hash", no);
    if (p != prev) return out(js, false, n, "tautan prev putus (baris dihapus/disisipkan/diurutkan ulang)", no);
    if (!ct_eq(h, hmac_hex(key, p + row))) return out(js, false, n, "hash salah (isi diubah atau kunci salah)", no);
    prev = h; n++; }
  if (want >= 0 && n != want) return out(js, false, n, "jumlah baris tidak cocok jangkar (ekor dipotong/ditambah)", no);
  if (!head.empty() && !ct_eq(head, prev)) return out(js, false, n, "hash terakhir tidak cocok jangkar", no);
  return out(js, true, n, "", 0); }

