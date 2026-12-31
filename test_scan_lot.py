import test_gudang  # skema + data uji modul gudang
import vexra_v31_erp as erp, vexra_v31_pos as pos, vexra_v31_base as v, vexra_v31_gudang as g
print("fungsi scan siap", callable(pos.a_scan_gudang))
u={"name":"uji","role":"owner"}
k=v.sql("SELECT kode FROM wms_bins WHERE qty>0 LIMIT 1").fetchone(); lok=v.sql("SELECT lokasi FROM wms_bins WHERE kode=%s AND qty>0 LIMIT 1",(k[0],)).fetchone()[0]
G="09506000134352"; pos.a_gtin_set({"gtin":G,"kode":k[0]},u)
print(pos.a_scan_gudang({"data":f"01{G}17990101"+"10X","mode":"cek"},u))
L=lambda: [(r[0],r[1],r[2]) for r in v.sql("SELECT lokasi,lot,qty FROM wms_lot ORDER BY 1,2").fetchall()]
S=lambda exp,lot,m: pos.a_scan_gudang({"data":f"01{G}17{exp}10{lot}","mode":m,"lokasi":lok},u)
pos.a_scan_gudang({"data":G,"mode":"pick","lokasi":lok,"qty":2},u)
S("300101","LAMA","taruh"); S("310101","BARU","taruh")
try: S("310101","BARU","pick"); raise SystemExit("FEFO LOLOS")
except erp.Bad as e: print(e)
S("300101","LAMA","pick"); assert L()==[(lok,"BARU",1)],L()
S("310101","SERI\x1d21N1","taruh") if g.belum_ditempatkan(k[0],g.kunci(k[0])) else None
r=pos.a_scan_gudang({"data":G,"mode":"cek"},u); assert r["letak"][0]["lokasi"]==lok; print("radar:",pos.a_radar_exp({},u)[:2])
v.sql("INSERT INTO qm_inspections(tenant_id,kode,qty,mutu,status,diperiksa_oleh,cabang,batch,catatan,dibuat) VALUES(%s,%s,1,'B','KARANTINA','x','','BARU','',now())",(erp.TENANT,k[0]))
try: S("310101","BARU","pick"); raise SystemExit("KARANTINA LOLOS")
except erp.Bad as e: print(e)
import base64, io, zxingcpp
from PIL import Image
bc=zxingcpp.create_barcode("(01)09506000134352(10)AB1",zxingcpp.BarcodeFormat.DataMatrix) if hasattr(zxingcpp,"create_barcode") else None
b=io.BytesIO()
img=Image.fromarray(__import__("numpy").array(bc.to_image(scale=8))) if bc else Image.fromarray(__import__("numpy").array(zxingcpp.write_barcode(zxingcpp.BarcodeFormat.QRCode,G,300,300)))
img.save(b,"PNG"); r=pos.a_baca_foto({"foto":base64.b64encode(b.getvalue()).decode()},u); print("foto:",repr(r["data"]))
v.sql("INSERT INTO wms_lot VALUES(%s,%s,%s,'RISIKO',%s,5000)",(erp.TENANT,lok,k[0],erp.today()))
assert any(x["lot"]=="RISIKO" and x["berisiko"]>0 for x in pos.a_radar_exp({},u)); print("radar berisiko OK")
v.sql("SELECT wms_lot_geser(%s,%s,'',%s,1)",(erp.TENANT,lok,k[0])); print("lacak:",pos.a_lacak_lot({"kode":k[0],"lot":"RISIKO"},u)["terkirim"][:1])
try: pos.a_scan_gudang({"data":G,"mode":"pick","lokasi":lok},{**u,"cabang":"LAIN"}); raise SystemExit("CABANG LOLOS")
except erp.Bad as e: print(e)
v.sql("INSERT INTO ent_varian VALUES(%s,'V-M',%s,%s,'M',3)",(erp.TENANT,k[0],k[0]))
V="4006381333931"; pos.a_gtin_set({"gtin":V,"kode":k[0],"sku":"V-M"},u)
W=lambda m,q=1: pos.a_scan_gudang({"data":V,"mode":m,"lokasi":lok,"qty":q},u)
W("taruh",3)
try: W("taruh"); raise SystemExit("VARIAN LEBIH LOLOS")
except erp.Bad as e: print(e)
W("pick"); v.sql("UPDATE ent_varian SET qty=1 WHERE sku='V-M'")
assert [(x["qty"]) for x in W("cek")["letak"]]==[1]; print("varian per bin OK")
print("lot:",[tuple(r) for r in v.sql("SELECT lot,qty FROM wms_lot").fetchall()]); print("TES SCAN LOT FEFO OK")

