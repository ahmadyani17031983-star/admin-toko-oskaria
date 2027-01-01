from datetime import datetime
import io
import json
import re
import time
import urllib.parse
from zoneinfo import ZoneInfo
import gspread
import pandas as pd
from PIL import Image, ImageDraw, ImageFont, ImageOps
import plotly.express as px
import streamlit as st
import streamlit.components.v1 as components

st.set_page_config(
    page_title="Kasir 58mm & Laporan Penjualan", page_icon="🍓", layout="wide"
)

NAMA_TOKO = "Oskaria f&b"
ALAMAT_TOKO = "Jl. Poros Pare - Tanrutedong Sidrap"
KONTAK_TOKO = "WA: 0851-7545-8884"
st.title(f"🍓 {NAMA_TOKO}")
if "pesan" in st.session_state:
  st.success(st.session_state.pop("pesan"))

@st.cache_resource(show_spinner=False)
def buka_spreadsheet():
  client = gspread.service_account_from_dict(
      dict(st.secrets["gcp_service_account"])
  )
  return client.open("Rekap_Pesanan_Toko")


@st.cache_data(ttl=30, show_spinner=False)
def baca_sheet(_ws, id_ws, versi, metode, *args):
  """Baca Google Sheets dengan cache 30 detik, coba ulang jika sibuk."""
  for percobaan in range(4):
    try:
      return getattr(_ws, metode)(*args)
    except gspread.exceptions.APIError as e:
      kode = e.response.status_code
      if kode not in (429, 500, 502, 503) or percobaan == 3:
        st.error(f"Google Sheets error {kode}: {e.response.text}")
        st.stop()
      time.sleep(2 ** (percobaan + 1))


@st.cache_resource(show_spinner=False)
def versi_sheet():
  return {}


class Lembar:
  """Worksheet dengan pembacaan ber-cache. Penulisan membuat tab itu dibaca ulang."""

  TULIS = {"append_row", "append_rows", "update", "update_cell",
           "batch_update",
           "delete_rows", "add_cols", "clear"}

  def __init__(self, ws):
    self._ws = ws

  def _baca(self, metode, *args):
    versi = versi_sheet().get(self._ws.id, 0)
    return baca_sheet(self._ws, self._ws.id, versi, metode, *args)

  def get_all_records(self):
    return self._baca("get_all_records")

  def row_values(self, baris):
    return self._baca("row_values", baris)

  def __getattr__(self, nama):
    asli = getattr(self._ws, nama)
    if nama not in self.TULIS:
      return asli

    def tulis(*args, **kwargs):
      try:
        return asli(*args, **kwargs)
      finally:
        versi = versi_sheet()
        versi[self._ws.id] = versi.get(self._ws.id, 0) + 1

    return tulis


@st.cache_resource(show_spinner=False)
def lembar_utama():
  return Lembar(buka_spreadsheet().sheet1)


try:
  spreadsheet = buka_spreadsheet()
  sheet = lembar_utama()
except Exception as e:
  st.error(f"Gagal terhubung ke Google Sheets. Detail: {e}")
  st.stop()


def ribuan(angka):
  return f"{angka:,.0f}".replace(",", ".")


def baca_rupiah(teks):
  """'5.000' -> 5000. None jika formatnya tidak jelas."""
  t = teks.strip().replace("Rp", "").replace(" ", "")
  if not t:
    return 0
  if re.fullmatch(r"\d+|\d{1,3}(\.\d{3})+|\d{1,3}(,\d{3})+", t):
    return int(t.replace(".", "").replace(",", ""))
  return None


def input_rupiah(wadah, label, value=0, key=None, di_form=False):
  teks = wadah.text_input(
      label, value=ribuan(value) if value else "", key=key, placeholder="0"
  )
  angka = baca_rupiah(teks)
  if angka is None:
    wadah.error("Tulis angka seperti 5.000 atau 150.000")
    if not di_form:
      st.stop()
    return 0
  if angka and not di_form:
    wadah.caption(f"Terbaca: Rp {ribuan(angka)}")
  return angka


def tampil_ribuan(data, kolom):
  return data.assign(
      **{k: data[k].map(ribuan) for k in kolom if k in data.columns}
  )


def bersihkan_angka(kolom):
  return pd.to_numeric(
      kolom.astype(str)
      .str.replace(r"Rp|\s|\.", "", regex=True)
      .str.replace(",", ".", regex=False),
      errors="coerce",
  ).fillna(0.0)


@st.cache_resource(show_spinner=False)
def buka_lembar(nama_ws, header_kolom, _data_awal=None):
  try:
    ws = spreadsheet.worksheet(nama_ws)
  except gspread.WorksheetNotFound:
    ws = spreadsheet.add_worksheet(
        title=nama_ws, rows="200", cols=str(len(header_kolom))
    )
    ws.append_row(header_kolom)
    if _data_awal:
      ws.append_rows(_data_awal, value_input_option="USER_ENTERED")
  return Lembar(ws)


def muat_atau_buat_sheet(nama_ws, header_kolom, data_awal=None):
  ws = buka_lembar(nama_ws, header_kolom, data_awal)
  records_ws = ws.get_all_records()
  df_ws = (
      pd.DataFrame(records_ws)
      if records_ws
      else pd.DataFrame(columns=header_kolom)
  )
  return ws, df_ws


ws_katalog, df_katalog = muat_atau_buat_sheet(
    "Katalog_Produk",
    ["Nama_Produk", "Harga_Satuan", "Stok_Harian"],
    [
        ["Parcel Buah Standar", 150000, 10],
        ["Parcel Buah + Puding", 200000, 10],
        ["Puding Cup", 15000, 25],
    ],
)
if not df_katalog.empty:
  df_katalog["Harga_Satuan"] = bersihkan_angka(df_katalog["Harga_Satuan"])
  df_katalog["Stok_Harian"] = bersihkan_angka(df_katalog["Stok_Harian"])
  df_katalog["Baris_Sheet"] = df_katalog.index + 2

ws_modal, df_modal = muat_atau_buat_sheet(
    "Belanja_Modal", ["Waktu", "Keterangan", "Kategori", "Nominal"]
)
if not df_modal.empty and "Nominal" in df_modal.columns:
  df_modal["Nominal"] = bersihkan_angka(df_modal["Nominal"])


ws_kas, df_kas = muat_atau_buat_sheet(
    "Kas_Masuk", ["Waktu", "Keterangan", "Metode", "Jumlah"]
)
if not df_kas.empty:
  df_kas["Jumlah"] = bersihkan_angka(df_kas["Jumlah"])


def catat_kas(jumlah, metode, keterangan, ref=""):
  """Catat uang yang benar-benar diterima, pada saat diterima."""
  if jumlah > 0:
    waktu = datetime.now(ZoneInfo("Asia/Makassar")).strftime("%Y-%m-%d %H:%M")
    ws_kas.append_row([waktu, keterangan, metode, int(jumlah), ref])


judul_kas = ws_kas.row_values(1)
if "Ref" not in judul_kas:
  if ws_kas.col_count <= len(judul_kas):
    ws_kas.add_cols(1)
  ws_kas.update_cell(1, len(judul_kas) + 1, "Ref")


def id_baru():
  return datetime.now(ZoneInfo("Asia/Makassar")).strftime("T%Y%m%d%H%M%S%f")


def batalkan_efek(id_trx, stok_json):
  """Kembalikan stok dan hapus catatan uang milik satu transaksi."""
  stok = json.loads(stok_json) if stok_json else {}
  ubah_stok = []
  for nama, qty in stok.items():
    cocok = df_katalog[df_katalog["Nama_Produk"] == nama]
    if not cocok.empty:
      ubah_stok.append({
          "range": f"C{int(cocok.iloc[0]['Baris_Sheet'])}",
          "values": [[int(cocok.iloc[0]["Stok_Harian"]) + int(qty)]],
      })
  if ubah_stok:
    ws_katalog.batch_update(ubah_stok)
  semua = ws_kas.get_all_values()
  kolom_ref = semua[0].index("Ref")
  # hapus dari bawah agar nomor baris di atasnya tidak bergeser
  for i in range(len(semua), 1, -1):
    baris = semua[i - 1]
    if len(baris) > kolom_ref and baris[kolom_ref] == id_trx:
      ws_kas.delete_rows(i)


def rapikan_sheet_otomatis(ws):
  semua = ws.get_all_values()
  if len(semua) <= 1:
    return 0
  standar = ["Waktu", "Pemesan", "HP", "Alamat", "Pesanan", "Ucapan",
             "Kirim", "Harga", "Status"]
  status_sah = ("Lunas", "DP", "Belum Bayar")
  cap = datetime.now(ZoneInfo("Asia/Makassar")).strftime("%Y%m%d_%H%M%S")
  ws.duplicate(new_sheet_name=f"Cadangan_{cap}")

  lebar = max(len(semua[0]), 9)
  header = semua[0] + [""] * (lebar - len(semua[0]))
  header[:9] = standar
  hasil = [header]
  for asli in semua[1:]:
    if not any(c.strip() for c in asli):
      continue
    b = asli + [""] * (lebar - len(asli))
    angka = lambda t: re.sub(r"[^\d]", "", t)
    sudah_benar = b[8].strip() in status_sah and angka(b[7])
    # format lama yang bergeser: kolom F berisi jumlah, status di kolom J
    if not sudah_benar and lebar >= 10 and b[9].strip() in status_sah:
      qty, pesanan = b[5].strip(), b[4]
      if qty.isdigit() and int(qty) > 1 and f"({qty})" not in pesanan:
        pesanan = f"{pesanan} ({qty})"
      b[4:10] = [pesanan, b[6], b[7], angka(b[8]) or "0", b[9], ""]
    elif sudah_benar:
      b[7] = angka(b[7])
    if b[2].strip() and b[2].strip() != "-":
      b[2] = "'" + b[2].strip().lstrip("'")
    hasil.append(b)
  ws.clear()
  ws.update(values=hasil, range_name="A1", value_input_option="USER_ENTERED")
  return len(hasil) - 1


def kurangi_stok_dari_teks(teks_pesanan, df_kat, ws_kat, terpotong):
  if df_kat.empty or not teks_pesanan:
    return []
  log_pengurangan, teks_lower = [], str(teks_pesanan).lower()
  df_sorted = df_kat.assign(
      panjang=df_kat["Nama_Produk"].astype(str).str.len()
  ).sort_values("panjang", ascending=False)
  ubah_stok = []
  for _, row in df_sorted.iterrows():
    nama_prod = str(row["Nama_Produk"]).strip()
    nama_lower = nama_prod.lower()
    if nama_lower and nama_lower in teks_lower:
      p1 = re.search(
          re.escape(nama_lower) + r"\s*[\(\[x\*]?\s*(\d+)", teks_lower
      )
      p2 = re.search(r"(\d+)\s*[x\*]?\s*" + re.escape(nama_lower), teks_lower)
      qty = int(p1.group(1)) if p1 else (int(p2.group(1)) if p2 else 1)
      stok_baru = max(int(row["Stok_Harian"]) - qty, 0)
      ubah_stok.append(
          {"range": f"C{int(row['Baris_Sheet'])}", "values": [[stok_baru]]}
      )
      terpotong[nama_prod] = int(row["Stok_Harian"]) - stok_baru
      log_pengurangan.append(f"{nama_prod} (-{qty} pcs, sisa {stok_baru})")
      teks_lower = teks_lower.replace(nama_lower, "")
  if ubah_stok:
    ws_kat.batch_update(ubah_stok)
  return log_pengurangan
def tampilkan_struk_thermal_58mm(info_struk):
  diskon = int(info_struk.get("diskon", 0))
  subtotal_asli = int(
      info_struk.get("subtotal_asli", info_struk["total"] + diskon)
  )
  baris_item_html, teks_wa_items = "", ""
  for it in info_struk["items"]:
    baris_item_html += (
        f'<div style="margin-bottom:4px;"><div'
        f' style="font-weight:bold;">{it["nama"]}</div><div'
        f' style="display:flex;justify-content:space-between;"><span>{it["qty"]}'
        f' x Rp {ribuan(it["harga"])}</span><span>Rp'
        f' {ribuan(it["subtotal"])}</span></div></div>'
    )
    teks_wa_items += (
        f"- {it['nama']} ({it['qty']} x Rp {ribuan(it['harga'])}) = Rp"
        f" {ribuan(it['subtotal'])}\n"
    )
  blok_diskon_html = (
      f'<div class="row"><span>Subtotal</span><span>Rp'
      f' {ribuan(subtotal_asli)}</span></div><div'
      f' class="row"><span>Diskon</span><span>-Rp'
      f" {ribuan(diskon)}</span></div>"
      if diskon > 0
      else ""
  )
  blok_diskon_wa = (
      f"Subtotal: Rp {ribuan(subtotal_asli)}\nDiskon  : -Rp {ribuan(diskon)}\n"
      if diskon > 0
      else ""
  )
  pesan_wa = (
      f"*{NAMA_TOKO}*\n{ALAMAT_TOKO}\n------------------------\nWaktu :"
      f" {info_struk['waktu']}\nPembeli: {info_struk['pembeli']}\nBayar :"
      f" {info_struk['metode']}"
      f" ({info_struk['status']})\n------------------------\n{teks_wa_items}------------------------\n{blok_diskon_wa}*TOTAL"
      f" : Rp {ribuan(info_struk['total'])}*\nDiterima: Rp"
      f" {ribuan(info_struk['tunai'])}\nKembali : Rp"
      f" {ribuan(info_struk['kembali'])}\n------------------------\nTerima kasih"
      " atas kunjungan Anda!"
  )
  link_wa = f"https://wa.me/?text={urllib.parse.quote(pesan_wa)}"
  data_json = json.dumps({
      "toko": NAMA_TOKO,
      "alamat": ALAMAT_TOKO,
      "kontak": KONTAK_TOKO,
      "waktu": info_struk["waktu"],
      "pembeli": info_struk["pembeli"],
      "metode": f"{info_struk['metode']} ({info_struk['status']})",
      "items": [
          {
              "nama": x["nama"],
              "detail": f"{x['qty']} x Rp {ribuan(x['harga'])}",
              "sub": f"Rp {ribuan(x['subtotal'])}",
          }
          for x in info_struk["items"]
      ],
      "ada_diskon": diskon > 0,
      "subtotal_asli": f"Rp {ribuan(subtotal_asli)}",
      "diskon": f"-Rp {ribuan(diskon)}",
      "total": f"Rp {ribuan(info_struk['total'])}",
      "tunai": f"Rp {ribuan(info_struk['tunai'])}",
      "kembali": f"Rp {ribuan(info_struk['kembali'])}",
  })
  html_struk = f"""<!DOCTYPE html><html><head><style>
  @media print{{@page{{margin:0;size:58mm auto;}}body{{margin:0;padding:0;}}.no-print{{display:none !important;}}}}
  body{{font-family:'Courier New',monospace;font-size:11px;width:48mm;margin:0 auto;color:#000;background:#fff;}}
  .center{{text-align:center;}}.bold{{font-weight:bold;}}.line{{border-top:1px dashed #000;margin:5px 0;}}
  .row{{display:flex;justify-content:space-between;margin:2px 0;}}
  .btn{{width:100%;padding:10px;margin-top:8px;color:#fff;border:none;border-radius:6px;font-size:12px;font-weight:bold;cursor:pointer;display:block;text-align:center;text-decoration:none;box-sizing:border-box;}}
  .btn-bt{{background:#1E3A8A;}}.btn-usb{{background:#475569;}}#bt-status{{font-size:10px;text-align:center;margin-top:5px;color:#1E3A8A;}}
  </style></head><body>
  <div class="center bold" style="font-size:13px;">{NAMA_TOKO}</div>
  <div class="center" style="font-size:10px;">{ALAMAT_TOKO}</div><div class="center" style="font-size:10px;">{KONTAK_TOKO}</div>
  <div class="line"></div>
  <div style="font-size:10px;">Waktu : {info_struk['waktu']}</div><div style="font-size:10px;">Pembeli: {info_struk['pembeli']}</div><div style="font-size:10px;">Bayar : {info_struk['metode']} ({info_struk['status']})</div>
  <div class="line"></div>{baris_item_html}<div class="line"></div>{blok_diskon_html}
  <div class="row bold" style="font-size:12px;"><span>TOTAL</span><span>Rp {ribuan(info_struk['total'])}</span></div>
  <div class="row"><span>Diterima</span><span>Rp {ribuan(info_struk['tunai'])}</span></div>
  <div class="row bold"><span>Kembali</span><span>Rp {ribuan(info_struk['kembali'])}</span></div>
  <div class="line"></div><div class="center" style="font-size:10px;margin-top:6px;">Terima Kasih Atas Kunjungan Anda!</div>
  <div class="no-print"><button class="btn btn-bt" onclick="cetakBluetooth()">🔵 Cetak Bluetooth (CP-58B)</button><div id="bt-status"></div><button class="btn btn-usb" onclick="window.print()">🖨️ Print Laptop / USB</button></div>
  <script>
  const STRUK={data_json};
  function rataKiriKanan(k,n,l=32){{let s=l-k.length-n.length;if(s<1)s=1;return k+" ".repeat(s)+n+"\\n";}}
  async function cetakBluetooth(){{
    const el=document.getElementById("bt-status");
    if(!navigator.bluetooth){{el.innerText="Gunakan Chrome di Android untuk Bluetooth.";return;}}
    try{{
      el.innerText="Mencari printer...";
      const dev=await navigator.bluetooth.requestDevice({{acceptAllDevices:true,optionalServices:["000018f0-0000-1000-8000-00805f9b34fb","e7810a71-73ae-499d-8c15-faa9aef0c3f2","49535343-fe7d-4ae5-8fa9-9fafd205e455"]}});
      const srv=await dev.gatt.connect();const svcs=await srv.getPrimaryServices();let ch=null;
      for(const s of svcs){{for(const c of await s.getCharacteristics()){{if(c.properties.write||c.properties.writeWithoutResponse){{ch=c;break;}}}}if(ch)break;}}
      if(!ch){{el.innerText="Karakteristik cetak tidak ditemukan.";return;}}
      const ESC="\\x1B";let t=ESC+"@"+ESC+"a\\x01"+ESC+"E\\x01"+STRUK.toko+"\\n"+ESC+"E\\x00"+STRUK.alamat+"\\n"+STRUK.kontak+"\\n--------------------------------\\n";
      t+=ESC+"a\\x00Waktu  : "+STRUK.waktu+"\\nPembeli: "+STRUK.pembeli+"\\nBayar  : "+STRUK.metode+"\\n--------------------------------\\n";
      for(const it of STRUK.items){{t+=it.nama+"\\n"+rataKiriKanan("  "+it.detail,it.sub);}}
      t+="--------------------------------\\n";
      if(STRUK.ada_diskon){{t+=rataKiriKanan("Subtotal",STRUK.subtotal_asli)+rataKiriKanan("Diskon",STRUK.diskon);}}
      t+=ESC+"E\\x01"+rataKiriKanan("TOTAL",STRUK.total)+ESC+"E\\x00"+rataKiriKanan("Diterima",STRUK.tunai)+ESC+"E\\x01"+rataKiriKanan("Kembali",STRUK.kembali)+ESC+"E\\x00";
      t+="--------------------------------\\n"+ESC+"a\\x01Terima Kasih Atas Kunjungan Anda!\\n\\n\\n";
      const b=new TextEncoder().encode(t);
      for(let i=0;i<b.length;i+=100){{const sl=b.slice(i,i+100);if(ch.properties.writeWithoutResponse)await ch.writeValueWithoutResponse(sl);else await ch.writeValue(sl);await new Promise(r=>setTimeout(r,30));}}
      el.innerText="✅ Struk berhasil dicetak!";
    }}catch(e){{el.innerText="Info: "+e.message;}}
  }}
  </script></body></html>"""
  components.html(html_struk, height=370 + (len(info_struk["items"]) * 32))
  st.markdown(
      f'<a href="{link_wa}" target="_blank" rel="noopener noreferrer"'
      ' style="display:block;width:100%;padding:12px;background-color:#15803D;color:white;text-align:center;text-decoration:none;border-radius:8px;font-weight:bold;margin-bottom:8px;">📲'
      " Buka & Kirim Struk ke WhatsApp</a>",
      unsafe_allow_html=True,
  )
  with st.expander("📋 Salin Teks Struk Manual (Jika WA Terblokir Browser)"):
    st.code(pesan_wa, language=None)


def tanpa_emoji(teks):
  return re.sub(r"[^\x20-\x7e\u00a0-\u024f\u2013-\u2022]", "", teks).strip()


def buat_gambar_poster_story(
    mode_single, daftar_item, foto_upload, warna_tema, judul_poster, catatan_promo
):
  if "Hijau" in warna_tema:
    bg_color, card_color, accent_color, text_main = (
        "#ECFDF5",
        "#FFFFFF",
        "#059669",
        "#064E3B",
    )
  elif "Merah" in warna_tema:
    bg_color, card_color, accent_color, text_main = (
        "#FFF1F2",
        "#FFFFFF",
        "#BE123C",
        "#881337",
    )
  else:
    bg_color, card_color, accent_color, text_main = (
        "#FFFBEB",
        "#FFFFFF",
        "#D97706",
        "#78350F",
    )

  judul_poster = tanpa_emoji(judul_poster)
  catatan_promo = tanpa_emoji(catatan_promo)
  daftar_item = [(tanpa_emoji(n), h, q) for n, h, q in daftar_item]

  img = Image.new("RGB", (1080, 1920), color=bg_color)
  draw = ImageDraw.Draw(img)

  try:
    font_toko = ImageFont.truetype("DejaVuSans-Bold.ttf", 54)
    font_judul = ImageFont.truetype("DejaVuSans-Bold.ttf", 62)
    font_produk_besar = ImageFont.truetype("DejaVuSans-Bold.ttf", 58)
    font_harga_besar = ImageFont.truetype("DejaVuSans-Bold.ttf", 68)
    font_item = ImageFont.truetype("DejaVuSans-Bold.ttf", 44)
    font_harga = ImageFont.truetype("DejaVuSans.ttf", 40)
    font_footer = ImageFont.truetype("DejaVuSans-Bold.ttf", 36)
  except Exception:
    font_toko = font_judul = font_produk_besar = font_harga_besar = (
        ImageFont.load_default()
    )
    font_item = font_harga = font_footer = ImageFont.load_default()

  draw.rectangle((0, 0, 1080, 240), fill=accent_color)
  draw.text((70, 65), NAMA_TOKO.upper(), fill="#FFFFFF", font=font_toko)
  draw.text(
      (70, 145), "Fresh Fruit Parcel & Dessert", fill="#F3F4F6", font=font_harga
  )
  draw.text((70, 310), judul_poster, fill=text_main, font=font_judul)

  if mode_single and daftar_item:
    nama_i, harga_i, stok_i = daftar_item[0]
    kotak_foto = (100, 420, 980, 1260)
    if foto_upload is not None:
      try:
        foto_pil = Image.open(foto_upload)
        foto_pil = ImageOps.exif_transpose(foto_pil).convert("RGB")
        foto_fit = ImageOps.fit(
            foto_pil, (880, 840), method=Image.Resampling.LANCZOS
        )
        draw.rounded_rectangle(
            (92, 412, 988, 1268), radius=32, fill=accent_color
        )
        img.paste(foto_fit, (100, 420))
      except Exception:
        draw.rounded_rectangle(
            kotak_foto, radius=32, fill=card_color, outline=accent_color, width=5
        )
        draw.text(
            (250, 810), "Foto Produk Segar", fill=accent_color, font=font_item
        )
    else:
      draw.rounded_rectangle(
          kotak_foto, radius=32, fill=card_color, outline=accent_color, width=5
      )
      draw.text(
          (230, 790),
          "Upload Foto Produk di Sebelah Kiri",
          fill=accent_color,
          font=font_harga,
      )

    draw.rounded_rectangle(
        (70, 1300, 1010, 1620),
        radius=30,
        fill=card_color,
        outline=accent_color,
        width=5,
    )
    draw.text((110, 1335), nama_i[:28], fill="#111827", font=font_produk_besar)
    draw.text((110, 1425), harga_i, fill=accent_color, font=font_harga_besar)
    teks_sub = (
        f"Sisa stok hari ini: {stok_i} pcs"
        if not catatan_promo.strip()
        else catatan_promo.strip()[:42]
    )
    draw.text((110, 1530), teks_sub, fill="#374151", font=font_harga)

  else:
    y_pos = 420
    if foto_upload is not None:
      try:
        foto_pil = Image.open(foto_upload)
        foto_pil = ImageOps.exif_transpose(foto_pil).convert("RGB")
        foto_fit = ImageOps.fit(
            foto_pil, (940, 420), method=Image.Resampling.LANCZOS
        )
        draw.rounded_rectangle(
            (64, 414, 1016, 846), radius=26, fill=accent_color
        )
        img.paste(foto_fit, (70, 420))
        y_pos = 880
      except Exception:
        y_pos = 420

    maks_tampil = 4 if foto_upload is not None else 6
    if daftar_item:
      for nama_i, harga_i, stok_i in daftar_item[:maks_tampil]:
        draw.rounded_rectangle(
            (70, y_pos, 1010, y_pos + 160),
            radius=26,
            fill=card_color,
            outline=accent_color,
            width=4,
        )
        draw.text((110, y_pos + 25), nama_i[:30], fill="#111827", font=font_item)
        info_bawah = f"{harga_i}   •   Sisa {stok_i} pcs"
        draw.text(
            (110, y_pos + 90), info_bawah, fill=accent_color, font=font_harga
        )
        y_pos += 185
    else:
      draw.text(
          (70, 460),
          "Pilih produk di sebelah kiri untuk menampilkan daftar.",
          fill="#374151",
          font=font_harga,
      )

  if not (mode_single and daftar_item):
    sisa_menu = len(daftar_item) - (4 if foto_upload is not None else 6)
    bawah = [f"+{sisa_menu} menu lainnya"] if sisa_menu > 0 else []
    if catatan_promo:
      bawah.append(catatan_promo)
    draw.text(
        (70, 1628), "  |  ".join(bawah)[:48], fill=text_main, font=font_harga
    )

  draw.rectangle((0, 1680, 1080, 1920), fill=accent_color)
  draw.text(
      (70, 1725),
      f"Pesan Sekarang: {KONTAK_TOKO}",
      fill="#FFFFFF",
      font=font_footer,
  )
  draw.text((70, 1795), ALAMAT_TOKO, fill="#F3F4F6", font=font_harga)

  buf_img = io.BytesIO()
  img.save(buf_img, format="PNG")
  return buf_img.getvalue()



if "keranjang_kasir" not in st.session_state:
  st.session_state.keranjang_kasir = []

if "struk_terakhir" not in st.session_state:
  st.session_state.struk_terakhir = None

records = sheet.get_all_records()
df = pd.DataFrame(records) if records else pd.DataFrame()
judul = sheet.row_values(1)
if not judul:
  judul = ["Waktu", "Pemesan", "HP", "Alamat", "Pesanan", "Ucapan", "Kirim",
           "Harga", "Status", "Dibayar", "ID", "Stok_Potong"]
  sheet.append_row(judul)
for kolom_baru in ("Dibayar", "ID", "Stok_Potong"):
  if kolom_baru not in judul:
    if sheet.col_count <= len(judul):
      sheet.add_cols(1)
    sheet.update_cell(1, len(judul) + 1, kolom_baru)
    judul.append(kolom_baru)
if not df.empty and "Harga" in df.columns:
  df["Harga"] = bersihkan_angka(df["Harga"])
  # data lama belum punya isi Dibayar: Lunas dianggap penuh, lainnya 0
  lama = df["Harga"].where(df["Status"] == "Lunas", 0)
  isi = df["Dibayar"] if "Dibayar" in df.columns else pd.Series("", index=df.index)
  df["Dibayar"] = bersihkan_angka(isi).where(isi.astype(str).str.strip() != "", lama)
  df["Baris_Sheet"] = df.index + 2

tab_pos, tab_wa, tab_katalog, tab_statistik, tab_promo, tab_tutup = st.tabs((
    "⚡ 1. Kasir & Struk 58mm",
    "📝 2. Order WA, Riwayat & Hapus",
    "📦 3. Katalog, Stok & Modal",
    "📊 4. Statistik, Laba & Export",
    "📲 5. Buat Story WA & Claude AI",
    "💰 6. Tutup Kas Harian",
))

with tab_pos:
  col_pos_kiri, col_pos_kanan = st.columns((1.2, 1))
  with col_pos_kiri:
    st.subheader("🛒 Tambah Produk ke Keranjang")
    opsi_produk = (
        df_katalog["Nama_Produk"].tolist() if not df_katalog.empty else []
    ) + ["+ Item Manual (Custom)"]
    pilih_item = st.selectbox("Pilih Produk:", opsi_produk, key="pos_pilih")
    if pilih_item == "+ Item Manual (Custom)":
      nama_item = st.text_input(
          "Ketik Nama Produk:", placeholder="Contoh: Parcel Spesial"
      )
      harga_default, stok_tersedia = 0, None
    else:
      row_kat = df_katalog[df_katalog["Nama_Produk"] == pilih_item].iloc[0]
      nama_item, harga_default, stok_tersedia = (
          pilih_item,
          int(row_kat["Harga_Satuan"]),
          int(row_kat["Stok_Harian"]),
      )
      st.caption(f"Sisa stok hari ini: **{stok_tersedia} pcs**")
    c_qty, c_hrg = st.columns(2)
    qty_item = c_qty.number_input("Jumlah (Qty):", min_value=1, value=1, step=1)
    hrg_item = input_rupiah(c_hrg, "Harga Satuan (Rp):", value=harga_default)
    if st.button("➕ Tambah ke Keranjang", use_container_width=True):
      if not nama_item.strip() or hrg_item <= 0:
        st.warning("Nama produk dan harga wajib diisi.")
      elif stok_tersedia is not None and qty_item + sum(
          x["qty"] for x in st.session_state.keranjang_kasir
          if x["nama"] == nama_item
      ) > stok_tersedia:
        st.error(f"Stok tidak cukup! Sisa stok {nama_item}: {stok_tersedia}.")
      else:
        st.session_state.keranjang_kasir.append({
            "nama": nama_item.strip(),
            "qty": int(qty_item),
            "harga": int(hrg_item),
            "subtotal": int(qty_item * hrg_item),
        })
        st.rerun()
    if st.session_state.keranjang_kasir:
      st.markdown("#### 🧾 Daftar Belanja Saat Ini")
      st.dataframe(
          tampil_ribuan(
              pd.DataFrame(st.session_state.keranjang_kasir),
              ["harga", "subtotal"],
          ).rename(
              columns={
                  "nama": "Produk",
                  "qty": "Qty",
                  "harga": "Harga",
                  "subtotal": "Subtotal",
              }
          ),
          use_container_width=True,
          hide_index=True,
      )
      if st.button("🗑️ Kosongkan Keranjang"):
        st.session_state.keranjang_kasir = []
        st.rerun()
      subtotal_belanja = sum(
          x["subtotal"] for x in st.session_state.keranjang_kasir
      )
      diskon_rp = input_rupiah(st, "🏷️ Diskon / Potongan Harga (Rp):", value=0)
      if diskon_rp > subtotal_belanja:
        st.warning("Diskon melebihi subtotal, jadi dibatasi.")
        diskon_rp = subtotal_belanja
      total_belanja = subtotal_belanja - diskon_rp
      if diskon_rp > 0:
        st.caption(
            f"Subtotal: Rp {ribuan(subtotal_belanja)} | Diskon: -Rp {ribuan(diskon_rp)}"
        )
      st.success(f"### TOTAL BELANJA: Rp {ribuan(total_belanja)}")
      c_byr1, c_byr2 = st.columns(2)
      nama_pembeli = c_byr1.text_input(
          "Nama Pembeli (Opsional):", placeholder="Kosongkan jika umum"
      )
      metode_bayar = c_byr2.selectbox(
          "Metode Bayar:", ("Tunai (Cash)", "Transfer / QRIS", "DP / Hutang")
      )
      if metode_bayar == "Tunai (Cash)":
        uang_diterima = input_rupiah(st, "Uang Diterima (Rp):", value=int(total_belanja))
        kembalian = max(uang_diterima - total_belanja, 0)
        status_bayar = "Lunas" if uang_diterima >= total_belanja else "DP"
        st.info(f"💵 **Uang Kembalian: Rp {ribuan(kembalian)}**")
      elif metode_bayar == "Transfer / QRIS":
        uang_diterima, kembalian, status_bayar = total_belanja, 0, "Lunas"
      else:
        uang_diterima = input_rupiah(st, "Uang DP Diterima (Rp):", value=0)
        cara_dp = st.selectbox("DP dibayar lewat:", ("Tunai", "Transfer / QRIS"))
        kembalian = 0
        status_bayar = "DP" if uang_diterima > 0 else "Belum Bayar"
      if st.button(
          "💾 Simpan Transaksi & Buat Struk",
          type="primary",
          use_container_width=True,
      ):
        waktu_wita = datetime.now(ZoneInfo("Asia/Makassar")).strftime(
            "%Y-%m-%d %H:%M"
        )
        ringkasan_item = ", ".join(
            f"{x['nama']} ({x['qty']})"
            for x in st.session_state.keranjang_kasir
        ) + (f" [Diskon Rp {ribuan(diskon_rp)}]" if diskon_rp > 0 else "")
        pembeli_final = nama_pembeli.strip()
        id_trx = id_baru()
        stok_potong = {}
        for x in st.session_state.keranjang_kasir:
          cocok = df_katalog[df_katalog["Nama_Produk"] == x["nama"]] if not df_katalog.empty else df_katalog
          if not cocok.empty:
            stok_potong[x["nama"]] = min(
                stok_potong.get(x["nama"], 0) + x["qty"],
                int(cocok.iloc[0]["Stok_Harian"]),
            )
        data_kasir = {
            "Waktu": waktu_wita,
            "Pemesan": pembeli_final,
            "Pesanan": ringkasan_item,
            "Kirim": f"Langsung ({metode_bayar})",
            "Harga": total_belanja,
            "Status": status_bayar,
            "Dibayar": min(uang_diterima, total_belanja),
            "ID": id_trx,
            "Stok_Potong": json.dumps(stok_potong),
        }
        sheet.append_row(
            [data_kasir.get(k, "") for k in judul],
            value_input_option="USER_ENTERED",
        )
        if metode_bayar == "Tunai (Cash)":
          cara_kas = "Tunai"
        elif metode_bayar == "Transfer / QRIS":
          cara_kas = "Transfer / QRIS"
        else:
          cara_kas = cara_dp
        catat_kas(
            min(uang_diterima, total_belanja),
            cara_kas,
            f"Kasir: {pembeli_final or 'Umum'} - {ringkasan_item}",
            id_trx,
        )
        if not df_katalog.empty:
          jumlah_per_produk = {}
          for x in st.session_state.keranjang_kasir:
            jumlah_per_produk[x["nama"]] = (
                jumlah_per_produk.get(x["nama"], 0) + x["qty"]
            )
          ubah_stok = []
          for nama_produk, qty_total in jumlah_per_produk.items():
            cocok = df_katalog[df_katalog["Nama_Produk"] == nama_produk]
            if not cocok.empty:
              ubah_stok.append({
                  "range": f"C{int(cocok.iloc[0]['Baris_Sheet'])}",
                  "values": [[max(int(cocok.iloc[0]["Stok_Harian"]) - qty_total, 0)]],
              })
          if ubah_stok:
            ws_katalog.batch_update(ubah_stok)
        st.session_state.struk_terakhir = {
            "waktu": waktu_wita,
            "pembeli": pembeli_final or "Pembeli Langsung",
            "metode": metode_bayar,
            "status": status_bayar,
            "items": list(st.session_state.keranjang_kasir),
            "subtotal_asli": subtotal_belanja,
            "diskon": diskon_rp,
            "total": total_belanja,
            "tunai": uang_diterima,
            "kembali": kembalian,
        }
        st.session_state.keranjang_kasir = []
        st.session_state.pesan = ("✅ Transaksi berhasil disimpan & stok diperbarui!")
        st.rerun()
  with col_pos_kanan:
    st.subheader("🖨️ Struk Nota Siap Cetak (58mm)")
    if st.session_state.struk_terakhir is not None:
      tampilkan_struk_thermal_58mm(st.session_state.struk_terakhir)
    else:
      st.info("Struk nota 58mm akan muncul di sini setelah transaksi disimpan.")
with tab_wa:
  col1, col2 = st.columns((1, 1.3))
  with col1:
    st.subheader("➕ Input Pesanan dari Format WA")
    teks_wa = st.text_area(
        "Tempel (Paste) Format Order WA dari Admin:",
        height=180,
        placeholder=(
            "Nama: Ibu Rina\nAlamat: Jl. Poros Rappang\nJenis order: Parcel"
            " Buah + Puding (2)\nUcapan : Cepat sembuh\nJam/tgl pengambilan :"
            " Besok jam 10\nPembayaran : tf"
        ),
    )
    harga = input_rupiah(st, "Total Harga (Rp)")
    status = st.selectbox("Status Bayar", ("Belum Bayar", "DP", "Lunas"))
    diterima_wa = input_rupiah(st, "Uang yang SUDAH diterima sekarang (Rp)")
    cara_wa = st.selectbox("Diterima lewat:", ("Transfer / QRIS", "Tunai"))
    auto_potong_stok = st.checkbox(
        "Otomatis kurangi stok katalog sesuai Jenis order", value=True
    )

    if st.button("💾 Simpan Pesanan WA", type="primary", use_container_width=True):
      if not teks_wa.strip():
        st.warning("Silakan tempel format pesanan WA terlebih dahulu.")
      elif status == "Lunas" and diterima_wa < harga:
        st.error("Status Lunas, tetapi uang diterima kurang dari total harga.")
      else:
        waktu_wita = datetime.now(ZoneInfo("Asia/Makassar")).strftime(
            "%Y-%m-%d %H:%M"
        )
        data = {
            "Waktu": waktu_wita,
            "Pemesan": "",
            "HP": "",
            "Alamat": "",
            "Pesanan": "",
            "Ucapan": "",
            "Kirim": "",
            "Harga": harga,
            "Status": status,
            "Dibayar": diterima_wa,
        }
        metode_wa = ""
        for b in teks_wa.strip().split("\n"):
          baris_bersih = b.strip()
          if baris_bersih.lower().startswith("note"):
            break
          if ":" in baris_bersih:
            k, v = baris_bersih.split(":", 1)
            k, v = k.lower().strip(), v.strip()
            if "ucapan" in k:
              data["Ucapan"] = v
            elif "alamat" in k:
              data["Alamat"] = v
            elif "pemesan" in k or ("nama" in k and not data["Pemesan"]):
              data["Pemesan"] = v
            elif "hp" in k or "telp" in k or ("penerima" in k and "nama" not in k):
              data["HP"] = f"'{v}"
            elif "jenis" in k or "pesanan" in k:
              data["Pesanan"] = v
            elif "jam" in k or "tgl" in k or "pengambilan" in k or "kirim" in k:
              data["Kirim"] = v
            elif "bayar" in k:
              metode_wa = v
            elif "order" in k:
              data["Pesanan"] = v

        if metode_wa:
          data["Kirim"] = (
              f"{data['Kirim']} ({metode_wa})".strip()
              if data["Kirim"]
              else metode_wa
          )
        id_trx = id_baru()
        stok_potong = {}
        info_stok_msg = ""
        if auto_potong_stok and data["Pesanan"]:
          hasil_potong = kurangi_stok_dari_teks(
              data["Pesanan"], df_katalog, ws_katalog, stok_potong
          )
          if hasil_potong:
            info_stok_msg = " | Stok terpotong: " + ", ".join(hasil_potong)
        data["ID"] = id_trx
        data["Stok_Potong"] = json.dumps(stok_potong)
        sheet.append_row(
            [data.get(k, "") for k in judul],
            value_input_option="USER_ENTERED",
        )
        catat_kas(
            diterima_wa,
            cara_wa,
            f"Order WA: {data['Pemesan'] or 'Umum'} - {data['Pesanan']}",
            id_trx,
        )

        st.session_state.pesan = (f"✅ Pesanan WA berhasil disimpan!{info_stok_msg}")
        st.rerun()

    if not df.empty and "Status" in df.columns:
      st.markdown("---")
      st.subheader("🔄 Update Status / Hapus Salah Input")
      nama_tampil = df["Pemesan"].astype(str).replace("", "Umum")
      df["Label_Pilih"] = (
          "Baris "
          + df["Baris_Sheet"].astype(str)
          + " | "
          + nama_tampil
          + " ("
          + df["Pesanan"].astype(str)
          + ") — ["
          + df["Status"].astype(str)
          + "]"
      )
      df_terbaru = df.iloc[::-1]
      pilihan_baris = st.selectbox(
          "Pilih Transaksi:",
          df_terbaru["Label_Pilih"].tolist(),
          key="sel_upd_status",
      )
      row_terpilih = df_terbaru[df_terbaru["Label_Pilih"] == pilihan_baris].iloc[
          0
      ]
      no_baris = int(row_terpilih["Baris_Sheet"])

      sub_upd, sub_del = st.tabs(["✅ Ubah Status Bayar", "🗑️ Hapus Transaksi"])
      with sub_upd:
        status_baru = st.selectbox(
            "Ubah Status Menjadi:",
            ("Lunas", "DP", "Belum Bayar"),
            key="upd_st",
        )
        sisa = max(int(row_terpilih["Harga"] - row_terpilih["Dibayar"]), 0)
        ke = st.session_state.get("hapus_ke", 0)
        terima_upd = input_rupiah(
            st,
            "Uang yang diterima saat ini (Rp), isi 0 jika tidak ada:",
            value=sisa if status_baru == "Lunas" else 0,
            key=f"upd_uang_{ke}_{no_baris}_{status_baru}",
        )
        cara_upd = st.selectbox(
            "Diterima lewat:", ("Tunai", "Transfer / QRIS"), key="upd_cara"
        )
        if st.button("✅ Simpan Perubahan Status", use_container_width=True):
          kolom_status_idx = list(df.columns).index("Status") + 1
          sheet.update_cell(no_baris, kolom_status_idx, status_baru)
          dibayar = row_terpilih["Dibayar"] + terima_upd
          if status_baru == "Lunas":
            dibayar = row_terpilih["Harga"]
          sheet.update_cell(no_baris, judul.index("Dibayar") + 1, int(dibayar))
          catat_kas(
              terima_upd,
              cara_upd,
              f"Pembayaran: {row_terpilih['Pemesan'] or 'Umum'}"
              f" - {row_terpilih['Pesanan']}",
              str(row_terpilih.get("ID", "")),
          )
          st.session_state.pesan = (
              f"Status {row_terpilih['Pemesan'] or 'Umum'} diubah ke"
              f" {status_baru}!"
          )
          st.rerun()
      with sub_del:
        st.warning(
            "Yakin ingin menghapus transaksi"
            f" **{row_terpilih['Pemesan'] or 'Umum'}**"
            f" ({row_terpilih['Pesanan']}) senilai **Rp"
            f" {ribuan(float(row_terpilih['Harga']))}**?"
        )
        konfirmasi_hapus = st.checkbox(
            "Ya, saya yakin transaksi ini salah input dan ingin dihapus",
            key=f"chk_del_{st.session_state.get('hapus_ke', 0)}_{no_baris}",
        )
        if st.button(
            "🗑️ Hapus Permanen dari Google Sheets",
            type="primary",
            use_container_width=True,
            disabled=not konfirmasi_hapus,
        ):
          id_hapus = str(row_terpilih.get("ID", "")).strip()
          sheet.delete_rows(no_baris)
          if id_hapus:
            batalkan_efek(id_hapus, str(row_terpilih.get("Stok_Potong", "")))
          st.session_state.hapus_ke = st.session_state.get("hapus_ke", 0) + 1
          st.session_state.pesan = ("Transaksi dihapus, stok dan catatan uang dikembalikan." if id_hapus
              else "Transaksi lama dihapus. Cek stok dan Tutup Kas secara manual.")
          st.rerun()

  with col2:
    st.subheader("📋 Riwayat Semua Transaksi")
    if not df.empty:
      filter_st = st.multiselect(
          "Filter Status:",
          ("Lunas", "DP", "Belum Bayar"),
          default=("Lunas", "DP", "Belum Bayar"),
      )
      df_tampil = df[df["Status"].isin(filter_st)].drop(
          columns=["Baris_Sheet", "Label_Pilih", "ID", "Stok_Potong"], errors="ignore"
      )
      st.dataframe(tampil_ribuan(df_tampil, ["Harga"]).iloc[::-1], use_container_width=True, hide_index=True)

      st.markdown("---")
      st.subheader("🖨️ Cetak Struk Ulang dari Riwayat")
      df_rev = df.iloc[::-1]
      pilih_cetak = st.selectbox(
          "Pilih Transaksi untuk Dicetak Ulang:",
          df_rev["Label_Pilih"].tolist(),
          key="sel_reprint",
      )
      if pilih_cetak:
        row_cetak = df_rev[df_rev["Label_Pilih"] == pilih_cetak].iloc[0]
        total_cetak = int(row_cetak["Harga"])
        metode_raw = str(row_cetak.get("Kirim", ""))
        metode_bersih = (
            metode_raw.replace("Langsung (", "").rstrip(")")
            if metode_raw.startswith("Langsung (")
            else (metode_raw if metode_raw else "Order WA / Transfer")
        )
        items_reprint = []
        teks_pesanan_raw = str(row_cetak.get("Pesanan", "Pesanan"))
        m_diskon = re.search(r"\[Diskon Rp ([\d.,]+)\]", teks_pesanan_raw)
        diskon_cetak = int(re.sub(r"\D", "", m_diskon[1])) if m_diskon else 0
        teks_pesanan_raw = re.sub(r"\s*\[Diskon.*?\]", "", teks_pesanan_raw)
        potongan_item = [
            p.strip() for p in teks_pesanan_raw.split(",") if p.strip()
        ]
        if len(potongan_item) == 1:
          m = re.match(r"^(.*?)\s*\((\d+)\)$", potongan_item[0])
          if m:
            nama_p, qty_p = m.group(1), int(m.group(2))
            items_reprint.append({
                "nama": nama_p,
                "qty": qty_p,
                "harga": total_cetak // max(qty_p, 1),
                "subtotal": total_cetak,
            })
          else:
            items_reprint.append({
                "nama": potongan_item[0],
                "qty": 1,
                "harga": total_cetak,
                "subtotal": total_cetak,
            })
        else:
          for idx_p, p_str in enumerate(potongan_item):
            m = re.match(r"^(.*?)\s*\((\d+)\)$", p_str)
            nama_p = m.group(1) if m else p_str
            qty_p = int(m.group(2)) if m else 1
            cocok_k = (
                df_katalog[df_katalog["Nama_Produk"] == nama_p]
                if not df_katalog.empty
                else pd.DataFrame()
            )
            hrg_k = (
                int(cocok_k.iloc[0]["Harga_Satuan"])
                if not cocok_k.empty
                else (total_cetak if idx_p == 0 else 0)
            )
            items_reprint.append({
                "nama": nama_p,
                "qty": qty_p,
                "harga": hrg_k,
                "subtotal": hrg_k * qty_p,
            })
        tampilkan_struk_thermal_58mm({
            "waktu": str(row_cetak.get("Waktu", "")),
            "pembeli": (
                str(row_cetak.get("Pemesan", "")).strip() or "Pembeli Langsung"
            ),
            "metode": metode_bersih,
            "status": str(row_cetak.get("Status", "Lunas")),
            "items": items_reprint,
            "subtotal_asli": total_cetak + diskon_cetak,
            "diskon": diskon_cetak,
            "total": total_cetak,
            "tunai": int(row_cetak["Dibayar"]),
            "kembali": 0,
        })
    else:
      st.info("Belum ada data pesanan.")
with tab_katalog:
  ck1, ck2 = st.columns(2)

  with ck1:
    st.subheader("📦 Katalog Produk & Stok Harian")
    sub_tambah, sub_edit, sub_reset = st.tabs(
        ["➕ Tambah Produk", "✏️ Edit / Hapus Produk", "🔄 Reset Stok Harian"]
    )

    with sub_tambah:
      with st.form("form_tambah_produk", clear_on_submit=True):
        p_nama = st.text_input("Nama Produk Baru:")
        p_harga = input_rupiah(st, "Harga Jual (Rp):", di_form=True)
        p_stok = st.number_input(
            "Stok Awal Hari Ini (pcs):", min_value=0, value=10, step=1
        )
        if st.form_submit_button(
            "➕ Simpan Produk ke Katalog", use_container_width=True
        ):
          if p_nama.strip() and p_harga > 0:
            ws_katalog.append_row(
                [p_nama.strip(), int(p_harga), int(p_stok)],
                value_input_option="USER_ENTERED",
            )
            st.session_state.pesan = (f"Produk '{p_nama}' ditambahkan!")
            st.rerun()
          else:
            st.warning("Nama produk dan harga wajib diisi.")

    with sub_edit:
      if not df_katalog.empty:
        pilih_edit_prod = st.selectbox(
            "Pilih Produk yang Akan Diedit / Dihapus:",
            df_katalog["Nama_Produk"].tolist(),
            key="sel_edit_prod",
        )
        row_edit = df_katalog[
            df_katalog["Nama_Produk"] == pilih_edit_prod
        ].iloc[0]
        baris_edit = int(row_edit["Baris_Sheet"])

        edit_nama = st.text_input(
            "Ubah Nama Produk:", value=str(row_edit["Nama_Produk"])
        )
        c_ed1, c_ed2 = st.columns(2)
        edit_harga = input_rupiah(c_ed1, "Ubah Harga Jual (Rp):", value=int(row_edit["Harga_Satuan"]))
        edit_stok = c_ed2.number_input(
            "Ubah Stok Harian (pcs):",
            min_value=0,
            value=int(row_edit["Stok_Harian"]),
            step=1,
        )

        c_btn_ed1, c_btn_ed2 = st.columns(2)
        if c_btn_ed1.button(
            "💾 Simpan Perubahan", type="primary", use_container_width=True
        ):
          if edit_nama.strip() and edit_harga > 0:
            ws_katalog.update(
                range_name=f"A{baris_edit}:C{baris_edit}",
                values=[[edit_nama.strip(), int(edit_harga), int(edit_stok)]],
                value_input_option="USER_ENTERED",
            )
            st.session_state.pesan = (f"Produk '{edit_nama}' berhasil diperbarui!")
            st.rerun()
          else:
            st.warning("Nama produk dan harga tidak boleh kosong.")

        if c_btn_ed2.button("🗑️ Hapus Produk Ini", use_container_width=True):
          ws_katalog.delete_rows(baris_edit)
          st.session_state.pesan = (f"Produk '{pilih_edit_prod}' berhasil dihapus!")
          st.rerun()
      else:
        st.info("Katalog masih kosong.")

    with sub_reset:
      if not df_katalog.empty:
        st.caption(
            "Gunakan tombol ini setiap pagi sebelum toko buka untuk mengatur"
            " ulang stok seluruh produk sekaligus."
        )
        stok_massal = st.number_input(
            "Setel Semua Produk ke Jumlah Stok (pcs):",
            min_value=0,
            value=10,
            step=1,
        )
        if st.button(
            "🔄 Reset Semua Stok Produk Sekarang",
            type="primary",
            use_container_width=True,
        ):
          jumlah_baris = len(df_katalog)
          nilai_baru = [[int(stok_massal)] for _ in range(jumlah_baris)]
          ws_katalog.update(
              range_name=f"C2:C{jumlah_baris + 1}",
              values=nilai_baru,
              value_input_option="USER_ENTERED",
          )
          st.session_state.pesan = (
              f"✅ Berhasil! Stok seluruh ({jumlah_baris}) produk diatur ulang"
              f" menjadi {stok_massal} pcs."
          )
          st.rerun()
      else:
        st.info("Katalog masih kosong.")

    if not df_katalog.empty:
      st.markdown("**📋 Daftar Produk Aktif**")
      st.dataframe(
          tampil_ribuan(df_katalog, ["Harga_Satuan"]).drop(
              columns=["Baris_Sheet"], errors="ignore"
          ),
          use_container_width=True,
          hide_index=True,
      )

  with ck2:
    st.subheader("💸 Catat Belanja Bahan / Modal Harian")
    with st.form("form_belanja_modal", clear_on_submit=True):
      m_ket = st.text_input(
          "Keterangan Belanja:", placeholder="Contoh: Beli Buah Apel, Cup, Pita"
      )
      m_kat = st.selectbox(
          "Kategori:",
          ("Bahan Baku", "Kemasan / Parcel", "Ongkir / Kurir", "Lainnya"),
      )
      m_nom = input_rupiah(st, "Nominal Keluar (Rp):", di_form=True)
      if st.form_submit_button(
          "💾 Catat Pengeluaran Modal", use_container_width=True
      ):
        if m_ket.strip() and m_nom > 0:
          waktu_wita = datetime.now(ZoneInfo("Asia/Makassar")).strftime(
              "%Y-%m-%d %H:%M"
          )
          ws_modal.append_row(
              [waktu_wita, m_ket.strip(), m_kat, int(m_nom)],
              value_input_option="USER_ENTERED",
          )
          st.session_state.pesan = ("Pengeluaran modal berhasil dicatat!")
          st.rerun()
        else:
          st.warning("Keterangan dan nominal wajib diisi.")

    if not df_modal.empty:
      st.dataframe(tampil_ribuan(df_modal, ["Nominal"]).iloc[::-1], use_container_width=True, hide_index=True)
with tab_statistik:
  st.subheader("📊 Statistik Penjualan & Laba Bersih")
  with st.expander(
      "🛠️ Perbaiki Data Google Sheets yang Bergeser (Klik 1x Saja)"
  ):
    st.caption(
        "Klik tombol ini sekali untuk merapikan kolom Google Sheets agar"
        " seluruh omzet dan struktur kolom sesuai header. Cadangan sheet"
        " dibuat otomatis lebih dulu."
    )
    if st.button("🔧 Rapikan & Sinkronkan Data Sekarang", type="primary"):
      jml = rapikan_sheet_otomatis(sheet)
      st.session_state.pesan = (
          f"✅ Selesai! {jml} transaksi berhasil dirapikan. Omzet & kolom"
          " sudah diperbarui."
      )
      st.rerun()

  if df.empty:
    st.info("Belum ada data penjualan untuk dianalisis.")
  else:
    df_stat = df.copy()
    df_stat["Tanggal"] = pd.to_datetime(
        df_stat["Waktu"], format="mixed", errors="coerce"
    ).dt.date

    tgl_min = df_stat["Tanggal"].dropna().min()
    tgl_max = df_stat["Tanggal"].dropna().max()

    semua_periode = st.checkbox(
        "Tampilkan semua tanggal (termasuk transaksi terbaru)", value=True
    )
    if not semua_periode and pd.notna(tgl_min) and pd.notna(tgl_max):
      c_tgl1, c_tgl2 = st.columns(2)
      mulai_tgl = c_tgl1.date_input("Dari Tanggal:", value=tgl_min)
      sampai_tgl = c_tgl2.date_input("Sampai Tanggal:", value=tgl_max)
      df_stat = df_stat[
          (df_stat["Tanggal"] >= mulai_tgl) & (df_stat["Tanggal"] <= sampai_tgl)
      ]
    else:
      mulai_tgl, sampai_tgl = tgl_min, tgl_max

    total_omzet = float(df_stat["Harga"].sum())
    omzet_lunas = float(df_stat["Dibayar"].sum())
    piutang_dp = float((df_stat["Harga"] - df_stat["Dibayar"]).clip(lower=0).sum())

    total_modal = 0.0
    df_mod_stat = pd.DataFrame()
    if not df_modal.empty:
      df_mod_stat = df_modal.copy()
      df_mod_stat["Tanggal"] = pd.to_datetime(
          df_mod_stat["Waktu"], format="mixed", errors="coerce"
      ).dt.date
      if not semua_periode and pd.notna(mulai_tgl) and pd.notna(sampai_tgl):
        df_mod_stat = df_mod_stat[
            (df_mod_stat["Tanggal"] >= mulai_tgl)
            & (df_mod_stat["Tanggal"] <= sampai_tgl)
        ]
      total_modal = float(df_mod_stat["Nominal"].sum())

    laba_bersih = omzet_lunas - total_modal

    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("Total Order", f"{len(df_stat)} Transaksi")
    m2.metric("Total Omzet", f"Rp {ribuan(total_omzet)}")
    m3.metric("Sudah Dibayar", f"Rp {ribuan(omzet_lunas)}")
    m4.metric("Belanja Modal", f"Rp {ribuan(total_modal)}")
    m5.metric("Keuntungan Bersih", f"Rp {ribuan(laba_bersih)}")

    if piutang_dp > 0:
      st.warning(
          f"⏳ Masih ada tagihan DP / Belum Bayar sebesar **Rp {ribuan(piutang_dp)}**."
      )

    df_export_jual = df_stat.drop(
        columns=["Baris_Sheet", "Label_Pilih", "Tanggal", "ID", "Stok_Potong"],
        errors="ignore"
    )
    df_export_modal = (
        df_mod_stat.drop(columns=["Tanggal"], errors="ignore")
        if not df_mod_stat.empty
        else pd.DataFrame(columns=["Waktu", "Keterangan", "Kategori", "Nominal"])
    )
    df_ringkasan = pd.DataFrame([{
        "Toko": NAMA_TOKO,
        "Periode": f"{mulai_tgl} s.d. {sampai_tgl}",
        "Total_Order": len(df_stat),
        "Total_Omzet_Rp": total_omzet,
        "Kas_Masuk_Lunas_Rp": omzet_lunas,
        "Piutang_DP_Rp": piutang_dp,
        "Belanja_Modal_Rp": total_modal,
        "Keuntungan_Bersih_Rp": laba_bersih,
    }])

    nama_file_dl = (
        f"Laporan_{NAMA_TOKO.replace(' ', '_')}_{mulai_tgl}_sd_{sampai_tgl}"
    )
    try:
      buffer_excel = io.BytesIO()
      with pd.ExcelWriter(buffer_excel, engine="openpyxl") as writer:
        df_ringkasan.to_excel(
            writer, index=False, sheet_name="Ringkasan_Laba"
        )
        df_export_jual.to_excel(
            writer, index=False, sheet_name="Riwayat_Penjualan"
        )
        df_export_modal.to_excel(
            writer, index=False, sheet_name="Belanja_Modal"
        )
      st.download_button(
          label="📥 Download Laporan Lengkap (.xlsx)",
          data=buffer_excel.getvalue(),
          file_name=f"{nama_file_dl}.xlsx",
          mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
      )
    except Exception:
      csv_data = df_export_jual.to_csv(index=False).encode("utf-8")
      st.download_button(
          label="📥 Download Laporan Penjualan (.csv)",
          data=csv_data,
          file_name=f"{nama_file_dl}.csv",
          mime="text/csv",
      )

    st.markdown("---")
    g1, g2 = st.columns(2)
    with g1:
      st.markdown("**📈 Tren Penjualan Harian (Rp)**")
      df_harian = (
          df_stat.groupby("Tanggal", as_index=False)["Harga"]
          .sum()
          .sort_values("Tanggal")
      )
      fig_harian = px.bar(
          df_harian,
          x="Tanggal",
          y="Harga",
          text="Harga",
          color_discrete_sequence=["#059669"],
      )
      fig_harian.update_traces(
          texttemplate="Rp %{text:,.0f}", textposition="outside"
      )
      fig_harian.update_layout(separators=",.")
      fig_harian.update_layout(separators=",.")
      st.plotly_chart(fig_harian, use_container_width=True)

    with g2:
      st.markdown("**🏆 Produk Paling Laris**")
      baris_terlaris = []
      harga_katalog_map = (
          dict(
              zip(
                  df_katalog["Nama_Produk"].astype(str).str.strip().str.lower(),
                  df_katalog["Harga_Satuan"],
              )
          )
          if not df_katalog.empty
          else {}
      )

      for _, r in df_stat.iterrows():
        teks_p = re.sub(
            r"\[Diskon.*?\]", "", str(r.get("Pesanan", ""))
        ).strip()
        if not teks_p:
          continue
        harga_transaksi = float(r.get("Harga", 0))
        daftar_item = [x.strip() for x in teks_p.split(",") if x.strip()]

        for item_str in daftar_item:
          m = re.match(r"^(.*?)\s*\((\d+)\)$", item_str)
          nama_bersih = m.group(1).strip() if m else item_str
          qty_item = int(m.group(2)) if m else 1

          if len(daftar_item) == 1 and harga_transaksi > 0:
            nilai_item = harga_transaksi
          else:
            hrg_sat = harga_katalog_map.get(nama_bersih.lower(), 0)
            nilai_item = (
                hrg_sat * qty_item
                if hrg_sat > 0
                else (harga_transaksi if len(daftar_item) == 1 else 0)
            )

          baris_terlaris.append({
              "Produk": nama_bersih,
              "Terjual_Pcs": qty_item,
              "Total_Nilai": nilai_item,
          })

      if baris_terlaris:
        df_produk = (
            pd.DataFrame(baris_terlaris)
            .groupby("Produk", as_index=False)
            .agg(
                Terjual_Pcs=("Terjual_Pcs", "sum"),
                Total_Nilai=("Total_Nilai", "sum"),
            )
            .sort_values(["Terjual_Pcs", "Total_Nilai"], ascending=False)
            .head(10)
        )
        df_produk["Total_Nilai"] = df_produk["Total_Nilai"].apply(
            lambda x: f"Rp {ribuan(x)}"
        )
        st.dataframe(df_produk, use_container_width=True, hide_index=True)
      else:
        st.info("Belum ada rincian produk.")


with tab_promo:
  st.subheader("📲 Buat Story WA Jualan + Claude AI (Mode Gratis)")
  st.caption(
      "Buat poster foto produk satuan (1 slide = 1 foto) maupun poster daftar"
      " menu lengkap beserta perintah caption siap salin untuk Claude AI."
  )

  col_pr1, col_pr2 = st.columns((1.15, 1))

  with col_pr1:
    st.markdown("#### 1️⃣ Pilih Jenis Slide & Produk")
    jenis_slide = st.radio(
        "Format Story WA yang Ingin Dibuat:",
        (
            "📸 Slide Produk Satuan (1 Foto Asli + Harga)",
            "📋 Slide Katalog Lengkap (Daftar Banyak Menu + Caption)",
        ),
        horizontal=True,
    )
    is_single_mode = "Satuan" in jenis_slide

    daftar_item_poster = []
    rincian_menu_teks = ""

    if not df_katalog.empty:
      semua_produk = df_katalog["Nama_Produk"].tolist()
      produk_ready = df_katalog[df_katalog["Stok_Harian"] > 0][
          "Nama_Produk"
      ].tolist()

      if is_single_mode:
        pilih_satu = st.selectbox(
            "Pilih 1 Produk untuk Foto Story:",
            options=semua_produk,
            key="promo_satu_produk",
        )
        pilihan_promo = [pilih_satu] if pilih_satu else []
      else:
        pilihan_promo = st.multiselect(
            "Pilih Produk yang Masuk ke Daftar Menu:",
            options=semua_produk,
            default=produk_ready if produk_ready else semua_produk,
            key="promo_multi_produk",
        )

      for nama_p in pilihan_promo:
        row_p = df_katalog[df_katalog["Nama_Produk"] == nama_p].iloc[0]
        hrg_p = int(row_p["Harga_Satuan"])
        stk_p = int(row_p["Stok_Harian"])
        rincian_menu_teks += (
            f"- {nama_p}: Rp {ribuan(hrg_p)} (Sisa stok: {stk_p} pcs)\n"
        )
        daftar_item_poster.append((nama_p, f"Rp {ribuan(hrg_p)}", stk_p))
    else:
      pilihan_promo = []
      st.warning("Katalog produk masih kosong. Tambahkan produk di Tab 3.")

    foto_produk_asli = st.file_uploader(
        "📸 Upload Foto Produk Asli dari Galeri / Kamera HP:",
        type=["jpg", "jpeg", "png", "webp"],
        help="Foto otomatis dipotong proporsional agar pas di layar HP.",
    )

    c_set1, c_set2 = st.columns(2)
    warna_tema = c_set1.selectbox(
        "Warna Tema Poster:",
        (
            "Hijau Segar (Buah & Alami)",
            "Merah Marun / Berry (Elegan)",
            "Krem Hangat (Puding & Dessert)",
        ),
    )
    judul_poster = c_set2.text_input(
        "Judul Atas Poster:",
        value="READY HARI INI! 🍓" if is_single_mode else "MENU READY HARI INI 📋",
    )

    catatan_tambahan = st.text_input(
        "Catatan Promo / Keterangan Singkat (Opsional):",
        placeholder=(
            "Contoh: Gratis kartu ucapan, bisa antar area Sidrap hari ini"
        ),
    )

    st.markdown("---")
    st.markdown("#### 2️⃣ Perintah Caption untuk Claude AI (Mode Gratis)")
    gaya_bahasa = st.selectbox(
        "Gaya Bahasa yang Diinginkan:",
        (
            "Ramah, Hangat & Menggugah Selera (Cocok Ibu-ibu & Keluarga)",
            "Singkat, Padat & Mendesak (Info Sisa Stok Terbatas / PO)",
            "Ceria & Kekinian (Cocok Hampers / Anak Muda)",
            "Sopan & Profesional (Cocok Parcel Ucapan / Instansi)",
        ),
    )

    if is_single_mode:
      prompt_claude = f"""Buatkan 2 variasi caption pendek & menarik untuk slide foto produk di WhatsApp Story toko '{NAMA_TOKO}' ({KONTAK_TOKO}).

Produk yang difoto:
{rincian_menu_teks if rincian_menu_teks else '- Parcel Buah Segar'}

Gaya bahasa: {gaya_bahasa}
Info tambahan: {catatan_tambahan if catatan_tambahan else 'Siap pesan antar area Sidrap atau ambil langsung di toko.'}

Aturan penulisan:
1. Maksimal 3-4 baris pendek per opsi agar tidak menutupi foto produk saat dibaca di Story WA.
2. Gunakan emoji buah/makanan yang pas.
3. Sertakan ajakan order langsung ke {KONTAK_TOKO}."""
    else:
      prompt_claude = f"""Buatkan caption lengkap tapi rapi untuk slide penutup (daftar menu) di WhatsApp Story toko '{NAMA_TOKO}' ({ALAMAT_TOKO}, {KONTAK_TOKO}).

Daftar produk & harga ready hari ini:
{rincian_menu_teks if rincian_menu_teks else '- Parcel Buah & Puding Segar'}

Gaya bahasa: {gaya_bahasa}
Info tambahan: {catatan_tambahan if catatan_tambahan else 'Bisa request kartu ucapan & kirim hari ini.'}

Aturan penulisan:
1. Buat 2 pilihan: Opsi 1 (Lengkap dengan daftar harga rapi pakai bullet/emoji), Opsi 2 (Singkat untuk reminder sore/last call).
2. Mudah dibaca di layar HP dan langsung memancing pembeli chat ke {KONTAK_TOKO}."""

    st.info(
        "💡 **Cara Pakai Gratis:** Klik ikon **Copy (Salin)** di pojok kanan atas"
        " kotak abu-abu di bawah ini, lalu buka aplikasi/web **Claude AI** dan"
        " tempel (*Paste*)."
    )
    st.code(prompt_claude, language="text")
    st.markdown(
        '<a href="https://claude.ai" target="_blank"'
        ' rel="noopener noreferrer"'
        ' style="display:block;width:100%;padding:11px;background-color:#D97706;color:white;text-align:center;text-decoration:none;border-radius:8px;font-weight:bold;">🚀'
        " Buka Claude.ai Sekarang</a>",
        unsafe_allow_html=True,
    )

  with col_pr2:
    st.markdown("#### 3️⃣ Hasil Poster Siap Upload WA Story")
    maks = 4 if foto_produk_asli is not None else 6
    if not is_single_mode and len(daftar_item_poster) > maks:
      st.warning(f"Poster hanya memuat {maks} dari {len(daftar_item_poster)} menu.")
    if st.button("🎨 Buat Poster", use_container_width=True):
      st.session_state.poster = buat_gambar_poster_story(
          mode_single=is_single_mode,
          daftar_item=daftar_item_poster,
          foto_upload=foto_produk_asli,
          warna_tema=warna_tema,
          judul_poster=judul_poster,
          catatan_promo=catatan_tambahan,
      )

    byte_poster = st.session_state.get("poster")
    if byte_poster:
      st.caption("Jika pilihan diubah, tekan Buat Poster lagi.")
      nama_file_poster = (
          f"Story_{pilihan_promo[0].replace(' ', '_')}.png"
          if (is_single_mode and pilihan_promo)
          else f"Story_Katalog_{NAMA_TOKO.replace(' ', '_')}.png"
      )

      st.image(
          byte_poster,
          caption="Pratinjau Ukuran Layar HP (1080 x 1920 px)",
          width=310,
      )
      st.download_button(
          label="📥 Download Poster Story (.PNG)",
          data=byte_poster,
          file_name=nama_file_poster,
          mime="image/png",
          type="primary",
          use_container_width=True,
      )

with tab_tutup:
  st.subheader("💰 Tutup Kas Harian")
  hari_ini = datetime.now(ZoneInfo("Asia/Makassar")).date()
  tgl = st.date_input("Tanggal:", value=hari_ini, key="tgl_tutup")

  kas_hari = df_kas[df_kas["Waktu"].astype(str).str.startswith(str(tgl))]
  total_masuk = kas_hari["Jumlah"].sum()
  tunai = kas_hari.loc[kas_hari["Metode"] == "Tunai", "Jumlah"].sum()
  transfer = kas_hari.loc[kas_hari["Metode"] == "Transfer / QRIS", "Jumlah"].sum()

  belanja = 0
  if not df_modal.empty:
    tgl_modal = pd.to_datetime(
        df_modal["Waktu"], format="mixed", errors="coerce"
    ).dt.date
    belanja = df_modal.loc[tgl_modal == tgl, "Nominal"].sum()

  st.metric("Total Uang Masuk", f"Rp {ribuan(total_masuk)}")
  k1, k2 = st.columns(2)
  k1.metric("Tunai", f"Rp {ribuan(tunai)}")
  k2.metric("Transfer / QRIS", f"Rp {ribuan(transfer)}")
  k3, k4 = st.columns(2)
  k3.metric("Belanja Modal", f"Rp {ribuan(belanja)}")
  k4.metric("Masuk dikurangi Belanja", f"Rp {ribuan(total_masuk - belanja)}")

  if kas_hari.empty:
    st.info("Belum ada uang masuk pada tanggal ini.")
  else:
    st.dataframe(tampil_ribuan(kas_hari, ["Jumlah"]).drop(columns=["Ref"], errors="ignore"), use_container_width=True, hide_index=True)

  with st.form("form_kas_manual", clear_on_submit=True):
    st.markdown("**➕ Tambah Pemasukan Manual**")
    ket_manual = st.text_input("Keterangan:")
    cara_manual = st.selectbox("Diterima lewat:", ("Tunai", "Transfer / QRIS"))
    jml_manual = input_rupiah(st, "Jumlah (Rp):", di_form=True)
    if st.form_submit_button("Simpan Pemasukan"):
      if ket_manual.strip() and jml_manual > 0:
        catat_kas(jml_manual, cara_manual, ket_manual.strip())
        st.rerun()
      else:
        st.warning("Keterangan dan jumlah wajib diisi.")

  if not kas_hari.empty:
    with st.expander("🗑️ Hapus catatan uang masuk yang salah"):
      pilihan = {
          f"Baris {i + 2} | {r['Keterangan']} | Rp {ribuan(r['Jumlah'])}": i + 2
          for i, r in kas_hari.iterrows()
      }
      label = st.selectbox("Pilih catatan:", list(pilihan), key="hapus_kas")
      if st.button("Hapus Catatan Ini"):
        ws_kas.delete_rows(pilihan[label])
        st.rerun()
