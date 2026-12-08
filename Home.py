from datetime import datetime
import io
import json
import re
import urllib.parse
from zoneinfo import ZoneInfo
import gspread
import pandas as pd
import plotly.express as px
import streamlit as st
import streamlit.components.v1 as components

st.set_page_config(
    page_title="Kasir 58mm & Laporan Penjualan",
    page_icon="🍓",
    layout="wide",
)

NAMA_TOKO = "Oskaria f&b"
ALAMAT_TOKO = "Jl. Poros Pare - Tanrutedong Sidrap"
KONTAK_TOKO = "WA: 0851-7545-8884"

st.title(f"🍓 {NAMA_TOKO}")

try:
  client = gspread.service_account_from_dict(
      dict(st.secrets["gcp_service_account"])
  )
  spreadsheet = client.open("Rekap_Pesanan_Toko")
  sheet = spreadsheet.sheet1
except Exception as e:
  st.error(
      "Gagal terhubung ke Google Sheets. Pastikan Secrets & nama file sudah"
      f" benar. Detail: {e}"
  )
  st.stop()


def muat_atau_buat_sheet(nama_ws, header_kolom, data_awal=None):
  try:
    ws = spreadsheet.worksheet(nama_ws)
  except gspread.WorksheetNotFound:
    ws = spreadsheet.add_worksheet(
        title=nama_ws, rows="200", cols=str(len(header_kolom))
    )
    ws.append_row(header_kolom)
    if data_awal:
      ws.append_rows(data_awal, value_input_option="USER_ENTERED")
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
  df_katalog["Harga_Satuan"] = pd.to_numeric(
      df_katalog["Harga_Satuan"], errors="coerce"
  ).fillna(0)
  df_katalog["Stok_Harian"] = pd.to_numeric(
      df_katalog["Stok_Harian"], errors="coerce"
  ).fillna(0)
  df_katalog["Baris_Sheet"] = df_katalog.index + 2

ws_modal, df_modal = muat_atau_buat_sheet(
    "Belanja_Modal",
    ["Waktu", "Keterangan", "Kategori", "Nominal"],
)
if not df_modal.empty and "Nominal" in df_modal.columns:
  df_modal["Nominal"] = (
      df_modal["Nominal"]
      .astype(str)
      .str.replace(r"[^\d]", "", regex=True)
      .replace("", "0")
      .astype(float)
  )


def kurangi_stok_dari_teks(teks_pesanan, df_kat, ws_kat):
  if df_kat.empty or not teks_pesanan:
    return []
  log_pengurangan = []
  teks_lower = str(teks_pesanan).lower()

  df_sorted = df_kat.assign(
      panjang=df_kat["Nama_Produk"].astype(str).str.len()
  ).sort_values("panjang", ascending=False)

  for _, row in df_sorted.iterrows():
    nama_prod = str(row["Nama_Produk"]).strip()
    nama_lower = nama_prod.lower()
    if nama_lower and nama_lower in teks_lower:
      qty = 1
      pola_setelah = re.search(
          re.escape(nama_lower) + r"\s*[\(\[x\*]?\s*(\d+)", teks_lower
      )
      pola_sebelum = re.search(
          r"(\d+)\s*[x\*]?\s*" + re.escape(nama_lower), teks_lower
      )
      if pola_setelah:
        qty = int(pola_setelah.group(1))
      elif pola_sebelum:
        qty = int(pola_sebelum.group(1))

      baris_k = int(row["Baris_Sheet"])
      stok_lama = int(row["Stok_Harian"])
      stok_baru = max(stok_lama - qty, 0)
      ws_kat.update_cell(baris_k, 3, stok_baru)
      log_pengurangan.append(f"{nama_prod} (-{qty} pcs, sisa {stok_baru})")
      teks_lower = teks_lower.replace(nama_lower, "")

  return log_pengurangan
def tampilkan_struk_thermal_58mm(info_struk):
  diskon = int(info_struk.get("diskon", 0))
  subtotal_asli = int(
      info_struk.get("subtotal_asli", info_struk["total"] + diskon)
  )

  baris_item_html = ""
  teks_wa_items = ""
  for it in info_struk["items"]:
    baris_item_html += f"""
        <div style="margin-bottom: 4px;">
            <div style="font-weight: bold;">{it['nama']}</div>
            <div style="display: flex; justify-content: space-between;">
                <span>{it['qty']} x Rp {it['harga']:,.0f}</span>
                <span>Rp {it['subtotal']:,.0f}</span>
            </div>
        </div>
        """
    teks_wa_items += (
        f"- {it['nama']} ({it['qty']} x Rp {it['harga']:,.0f}) = Rp"
        f" {it['subtotal']:,.0f}\n"
    )

  blok_diskon_html = ""
  blok_diskon_wa = ""
  if diskon > 0:
    blok_diskon_html = f"""
        <div class="row"><span>Subtotal</span><span>Rp {subtotal_asli:,.0f}</span></div>
        <div class="row"><span>Diskon</span><span>-Rp {diskon:,.0f}</span></div>
    """
    blok_diskon_wa = (
        f"Subtotal: Rp {subtotal_asli:,.0f}\nDiskon  : -Rp {diskon:,.0f}\n"
    )

  pesan_wa = (
      f"*{NAMA_TOKO}*\n{ALAMAT_TOKO}\n------------------------\n"
      f"Waktu : {info_struk['waktu']}\nPembeli: {info_struk['pembeli']}\n"
      f"Bayar : {info_struk['metode']} ({info_struk['status']})\n"
      f"------------------------\n{teks_wa_items}------------------------\n"
      f"{blok_diskon_wa}"
      f"*TOTAL : Rp {info_struk['total']:,.0f}*\n"
      f"Diterima: Rp {info_struk['tunai']:,.0f}\n"
      f"Kembali : Rp {info_struk['kembali']:,.0f}\n"
      "------------------------\nTerima kasih atas kunjungan Anda!"
  )
  link_wa = f"https://whatsapp.com{urllib.parse.quote(pesan_wa)}"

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
              "detail": f"{x['qty']} x Rp {x['harga']:,.0f}",
              "sub": f"Rp {x['subtotal']:,.0f}",
          }
          for x in info_struk["items"]
      ],
      "ada_diskon": diskon > 0,
      "subtotal_asli": f"Rp {subtotal_asli:,.0f}",
      "diskon": f"-Rp {diskon:,.0f}",
      "total": f"Rp {info_struk['total']:,.0f}",
      "tunai": f"Rp {info_struk['tunai']:,.0f}",
      "kembali": f"Rp {info_struk['kembali']:,.0f}",
  })

  html_struk = f"""
    <!DOCTYPE html>
    <html>
    <head>
    <style>
        @media print {{
            @page {{ margin: 0; size: 58mm auto; }}
            body {{ margin: 0; padding: 0; }}
            .no-print {{ display: none !important; }}
        }}
        body {{
            font-family: 'Courier New', monospace; font-size: 11px;
            width: 48mm; margin: 0 auto; color: #000; background: #fff;
        }}
        .center {{ text-align: center; }}
        .bold {{ font-weight: bold; }}
        .line {{ border-top: 1px dashed #000; margin: 5px 0; }}
        .row {{ display: flex; justify-content: space-between; margin: 2px 0; }}
        .btn {{
            width: 100%; padding: 10px; margin-top: 8px; color: #fff;
            border: none; border-radius: 6px; font-size: 12px; font-weight: bold;
            cursor: pointer; display: block; text-align: center;
            text-decoration: none; box-sizing: border-box;
        }}
        .btn-bt {{ background: #1E3A8A; }}
        .btn-usb {{ background: #475569; }}
        #bt-status {{ font-size: 10px; text-align: center; margin-top: 5px; color: #1E3A8A; }}
    </style>
    </head>
    <body>
        <div class="center bold" style="font-size: 13px;">{NAMA_TOKO}</div>
        <div class="center" style="font-size: 10px;">{ALAMAT_TOKO}</div>
        <div class="center" style="font-size: 10px;">{KONTAK_TOKO}</div>
        <div class="line"></div>
        <div style="font-size: 10px;">Waktu : {info_struk['waktu']}</div>
        <div style="font-size: 10px;">Pembeli: {info_struk['pembeli']}</div>
        <div style="font-size: 10px;">Bayar : {info_struk['metode']} ({info_struk['status']})</div>
        <div class="line"></div>
        {baris_item_html}
        <div class="line"></div>
        {blok_diskon_html}
        <div class="row bold" style="font-size: 12px;"><span>TOTAL</span><span>Rp {info_struk['total']:,.0f}</span></div>
        <div class="row"><span>Diterima</span><span>Rp {info_struk['tunai']:,.0f}</span></div>
        <div class="row bold"><span>Kembali</span><span>Rp {info_struk['kembali']:,.0f}</span></div>
        <div class="line"></div>
        <div class="center" style="font-size: 10px; margin-top: 6px;">Terima Kasih Atas Kunjungan Anda!</div>
        <div class="no-print">
            <button class="btn btn-bt" onclick="cetakBluetooth()">🔵 Cetak Bluetooth (CP-58B)</button>
            <div id="bt-status"></div>
            <button class="btn btn-usb" onclick="window.print()">🖨️ Print Laptop / USB</button>
        </div>
        <script>
        const STRUK = {data_json};
        function rataKiriKanan(kiri, kanan, lebar = 32) {{
            let spasi = lebar - kiri.length - kanan.length;
            if (spasi < 1) spasi = 1;
            return kiri + " ".repeat(spasi) + kanan + "\\n";
        }}
        async function cetakBluetooth() {{
            const statusEl = document.getElementById("bt-status");
            if (!navigator.bluetooth) {{
                statusEl.innerText = "Gunakan Google Chrome di HP Android untuk cetak Bluetooth.";
                return;
            }}
            try {{
                statusEl.innerText = "Mencari printer Bluetooth...";
                const device = await navigator.bluetooth.requestDevice({{
                    acceptAllDevices: true,
                    optionalServices: [
                        "000018f0-0000-1000-8000-00805f9b34fb",
                        "e7810a71-73ae-499d-8c15-faa9aef0c3f2",
                        "49535343-fe7d-4ae5-8fa9-9fafd205e455"
                    ]
                }});
                statusEl.innerText = "Menyambungkan ke " + (device.name || "Printer") + "...";
                const server = await device.gatt.connect();
                const services = await server.getPrimaryServices();
                let charCetak = null;
                for (const svc of services) {{
                    const chars = await svc.getCharacteristics();
                    for (const ch of chars) {{
                        if (ch.properties.write || ch.properties.writeWithoutResponse) {{
                            charCetak = ch;
                            break;
                        }}
                    }}
                    if (charCetak) break;
                }}
                if (!charCetak) {{
                    statusEl.innerText = "Karakteristik cetak tidak ditemukan.";
                    return;
                }}
                const ESC = "\\x1B";
                let teks = ESC + "@";
                teks += ESC + "a\\x01" + ESC + "E\\x01" + STRUK.toko + "\\n" + ESC + "E\\x00";
                teks += STRUK.alamat + "\\n" + STRUK.kontak + "\\n--------------------------------\\n";
                teks += ESC + "a\\x00Waktu  : " + STRUK.waktu + "\\nPembeli: " + STRUK.pembeli + "\\nBayar  : " + STRUK.metode + "\\n--------------------------------\\n";
                for (const it of STRUK.items) {{
                    teks += it.nama + "\\n" + rataKiriKanan("  " + it.detail, it.sub);
                }}
                teks += "--------------------------------\\n";
                if (STRUK.ada_diskon) {{
                    teks += rataKiriKanan("Subtotal", STRUK.subtotal_asli);
                    teks += rataKiriKanan("Diskon", STRUK.diskon);
                }}
                teks += ESC + "E\\x01" + rataKiriKanan("TOTAL", STRUK.total) + ESC + "E\\x00";
                teks += rataKiriKanan("Diterima", STRUK.tunai);
                teks += ESC + "E\\x01" + rataKiriKanan("Kembali", STRUK.kembali) + ESC + "E\\x00";
                teks += "--------------------------------\\n" + ESC + "a\\x01Terima Kasih Atas Kunjungan Anda!\\n\\n\\n";
                const dataBytes = new TextEncoder().encode(teks);
                for (let i = 0; i < dataBytes.length; i += 100) {{
                    const slice = dataBytes.slice(i, i + 100);
                    if (charCetak.properties.writeWithoutResponse) {{
                        await charCetak.writeValueWithoutResponse(slice);
                    }} else {{
                        await charCetak.writeValue(slice);
                    }}
                    await new Promise(r => setTimeout(r, 30));
                }}
                statusEl.innerText = "✅ Struk berhasil dicetak!";
            }} catch (err) {{
                statusEl.innerText = "Info: " + err.message;
            }}
        }}
        </script>
    </body>
    </html>
    """
  tinggi_box = 370 + (len(info_struk["items"]) * 32)
  components.html(html_struk, height=tinggi_box)

  st.markdown(
      f'<a href="{link_wa}" target="_blank" rel="noopener noreferrer"'
      ' style="display:block;width:100%;padding:12px;background-color:#15803D;color:white;text-align:center;text-decoration:none;border-radius:8px;font-weight:bold;margin-bottom:8px;">📲'
      " Buka & Kirim Struk ke WhatsApp</a>",
      unsafe_allow_html=True,
  )
  with st.expander("📋 Salin Teks Struk Manual (Jika WA Terblokir Browser)"):
    st.code(pesan_wa, language=None)
if "keranjang_kasir" not in st.session_state:
  st.session_state.keranjang_kasir = []
if "struk_terakhir" not in st.session_state:
  st.session_state.struk_terakhir = None

records = sheet.get_all_records()
df = pd.DataFrame(records) if records else pd.DataFrame()
if not df.empty and "Harga" in df.columns:
  df["Harga"] = (
      df["Harga"]
      .astype(str)
      .str.replace(r"[^\d]", "", regex=True)
      .replace("", "0")
      .astype(float)
  )
  df["Baris_Sheet"] = df.index + 2

tab_pos, tab_wa, tab_katalog, tab_statistik = st.tabs((
    "⚡ 1. Kasir & Struk 58mm",
    "📝 2. Order WA, Riwayat & Hapus",
    "📦 3. Katalog, Stok & Modal",
    "📊 4. Statistik, Laba & Export",
))

# =====================================================================
# TAB 1: KASIR JUAL LANGSUNG + KERANJANG + DISKON + STRUK 58MM
# =====================================================================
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
      harga_default = 0
      stok_tersedia = None
    else:
      row_kat = df_katalog[df_katalog["Nama_Produk"] == pilih_item].iloc[0]
      nama_item = pilih_item
      harga_default = int(row_kat["Harga_Satuan"])
      stok_tersedia = int(row_kat["Stok_Harian"])
      st.caption(f"Sisa stok hari ini: **{stok_tersedia} pcs**")

    c_qty, c_hrg = st.columns(2)
    qty_item = c_qty.number_input("Jumlah (Qty):", min_value=1, value=1, step=1)
    hrg_item = c_hrg.number_input(
        "Harga Satuan (Rp):", min_value=0, value=harga_default, step=5000
    )

    if st.button("➕ Tambah ke Keranjang", use_container_width=True):
      if not nama_item.strip() or hrg_item <= 0:
        st.warning("Nama produk dan harga wajib diisi.")
      elif stok_tersedia is not None and qty_item > stok_tersedia:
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
      df_cart = pd.DataFrame(st.session_state.keranjang_kasir)
      st.dataframe(
          df_cart.rename(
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
      diskon_rp = st.number_input(
          "🏷️ Diskon / Potongan Harga (Rp):",
          min_value=0,
          max_value=int(subtotal_belanja),
          value=0,
          step=5000,
      )
      total_belanja = max(subtotal_belanja - diskon_rp, 0)

      if diskon_rp > 0:
        st.caption(
            f"Subtotal: Rp {subtotal_belanja:,.0f} | Diskon: -Rp {diskon_rp:,.0f}"
        )
      st.success(f"### TOTAL BELANJA: Rp {total_belanja:,.0f}")

      c_byr1, c_byr2 = st.columns(2)
      nama_pembeli = c_byr1.text_input(
          "Nama Pembeli (Opsional):", placeholder="Pembeli Langsung"
      )
      metode_bayar = c_byr2.selectbox(
          "Metode Bayar:", ("Tunai (Cash)", "Transfer / QRIS", "DP / Hutang")
      )

      if metode_bayar == "Tunai (Cash)":
        uang_diterima = st.number_input(
            "Uang Diterima (Rp):",
            min_value=0,
            value=int(total_belanja),
            step=5000,
        )
        kembalian = max(uang_diterima - total_belanja, 0)
        status_bayar = "Lunas" if uang_diterima >= total_belanja else "DP"
        st.info(f"💵 **Uang Kembalian: Rp {kembalian:,.0f}**")
      elif metode_bayar == "Transfer / QRIS":
        uang_diterima = total_belanja
        kembalian = 0
        status_bayar = "Lunas"
      else:
        uang_diterima = st.number_input(
            "Uang DP Diterima (Rp):", min_value=0, value=0, step=5000
        )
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
        )
        if diskon_rp > 0:
          ringkasan_item += f" [Diskon Rp {diskon_rp:,.0f}]"

        pembeli_final = (
            nama_pembeli.strip() if nama_pembeli.strip() else "Pembeli Langsung"
        )

        baris_baru = [
            waktu_wita,
            pembeli_final,
            "-",
            f"Toko ({metode_bayar})",
            ringkasan_item,
            "-",
            "Langsung",
            total_belanja,
            status_bayar,
        ]
        if not sheet.row_values(1):
          sheet.append_row([
              "Waktu",
              "Pemesan",
              "HP",
              "Alamat",
              "Pesanan",
              "Ucapan",
              "Kirim",
              "Harga",
              "Status",
          ])
        sheet.append_row(baris_baru, value_input_option="USER_ENTERED")

        if not df_katalog.empty:
          for x in st.session_state.keranjang_kasir:
            cocok = df_katalog[df_katalog["Nama_Produk"] == x["nama"]]
            if not cocok.empty:
              baris_k = int(cocok.iloc[0]["Baris_Sheet"])
              stok_baru = max(int(cocok.iloc[0]["Stok_Harian"]) - x["qty"], 0)
              ws_katalog.update_cell(baris_k, 3, stok_baru)

        st.session_state.struk_terakhir = {
            "waktu": waktu_wita,
            "pembeli": pembeli_final,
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
        st.success("✅ Transaksi berhasil disimpan & stok diperbarui!")
        st.rerun()

  with col_pos_kanan:
    st.subheader("🖨️ Struk Nota Siap Cetak (58mm)")
    if st.session_state.struk_terakhir is not None:
      tampilkan_struk_thermal_58mm(st.session_state.struk_terakhir)
    else:
      st.info(
          "Struk nota 58mm akan otomatis muncul di sini setelah transaksi"
          " disimpan."
      )
# =====================================================================
# TAB 2: ORDER WA, UPDATE STATUS, HAPUS SALAH INPUT & CETAK STRUK ULANG
# =====================================================================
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
    harga = st.number_input("Total Harga (Rp)", min_value=0, step=5000)
    status = st.selectbox("Status Bayar", ("Belum Bayar", "DP", "Lunas"))
    auto_potong_stok = st.checkbox(
        "Otomatis kurangi stok katalog sesuai Jenis order",
        value=True,
    )

    if st.button("💾 Simpan Pesanan WA", type="primary", use_container_width=True):
      if not teks_wa.strip():
        st.warning("Silakan tempel format pesanan WA terlebih dahulu.")
      else:
        waktu_wita = datetime.now(ZoneInfo("Asia/Makassar")).strftime(
            "%Y-%m-%d %H:%M"
        )
        data = {
            "Waktu": waktu_wita,
            "Pemesan": "",
            "HP": "-",
            "Alamat": "",
            "Pesanan": "",
            "Ucapan": "",
            "Kirim": "",
            "Harga": harga,
            "Status": status,
        }
        metode_wa = ""
        for b in teks_wa.strip().split("\n"):
          baris_bersih = b.strip()
          if baris_bersih.lower().startswith("note"):
            break
          if ":" in baris_bersih:
            k, v = baris_bersih.split(":", 1)
            k, v = k.lower().strip(), v.strip()
            if "nama" in k or "pemesan" in k:
              data["Pemesan"] = v
            elif "hp" in k or "penerima" in k or "telp" in k:
              data["HP"] = f"'{v}"
            elif "alamat" in k:
              data["Alamat"] = v
            elif "jenis" in k or "order" in k or "pesanan" in k:
              data["Pesanan"] = v
            elif "ucapan" in k:
              data["Ucapan"] = v
            elif "jam" in k or "tgl" in k or "pengambilan" in k or "kirim" in k:
              data["Kirim"] = v
            elif "pembayaran" in k or "bayar" in k:
              metode_wa = v

        if metode_wa:
          data["Kirim"] = (
              f"{data['Kirim']} ({metode_wa})".strip()
              if data["Kirim"]
              else metode_wa
          )

        if not sheet.row_values(1):
          sheet.append_row(list(data.keys()))

        sheet.append_row(
            list(data.values()), value_input_option="USER_ENTERED"
        )

        info_stok_msg = ""
        if auto_potong_stok and data["Pesanan"]:
          hasil_potong = kurangi_stok_dari_teks(
              data["Pesanan"], df_katalog, ws_katalog
          )
          if hasil_potong:
            info_stok_msg = " | Stok terpotong: " + ", ".join(hasil_potong)

        st.success(f"✅ Pesanan WA berhasil disimpan!{info_stok_msg}")
        st.rerun()

    if not df.empty and "Status" in df.columns:
      st.markdown("---")
      st.subheader("🔄 Update Status / Hapus Salah Input")
      df["Label_Pilih"] = (
          "Baris "
          + df["Baris_Sheet"].astype(str)
          + " | "
          + df["Pemesan"].astype(str)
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
        if st.button("✅ Simpan Perubahan Status", use_container_width=True):
          kolom_status_idx = list(df.columns).index("Status") + 1
          sheet.update_cell(no_baris, kolom_status_idx, status_baru)
          st.success(
              f"Status {row_terpilih['Pemesan']} diubah ke {status_baru}!"
          )
          st.rerun()

      with sub_del:
        st.warning(
            f"Yakin ingin menghapus transaksi **{row_terpilih['Pemesan']}**"
            f" ({row_terpilih['Pesanan']}) senilai **Rp"
            f" {float(row_terpilih['Harga']):,.0f}**?"
        )
        konfirmasi_hapus = st.checkbox(
            "Ya, saya yakin transaksi ini salah input dan ingin dihapus",
            key="chk_del_trx",
        )
        if st.button(
            "🗑️ Hapus Permanen dari Google Sheets",
            type="primary",
            use_container_width=True,
            disabled=not konfirmasi_hapus,
        ):
          sheet.delete_rows(no_baris)
          st.success("Transaksi berhasil dihapus!")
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
          columns=["Baris_Sheet", "Label_Pilih"], errors="ignore"
      )
      st.dataframe(df_tampil.iloc[::-1], use_container_width=True, hide_index=True)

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
        metode_raw = str(row_cetak.get("Alamat", "Order WA"))
        metode_bersih = (
            metode_raw.replace("Toko (", "").replace(")", "")
            if metode_raw.startswith("Toko (")
            else "Order WA / Transfer"
        )

        items_reprint = []
        teks_pesanan_raw = str(row_cetak.get("Pesanan", "Pesanan"))
        potongan_item = [
            p.strip() for p in teks_pesanan_raw.split(",") if p.strip()
        ]
        if len(potongan_item) == 1:
          m = re.match(r"^(.*?)\s*\((\d+)\)$", potongan_item[0])
          if m:
            nama_p, qty_p = m.group(1), int(m.group(2))
            hrg_sat = total_cetak // max(qty_p, 1)
            items_reprint.append({
                "nama": nama_p,
                "qty": qty_p,
                "harga": hrg_sat,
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

        info_reprint = {
            "waktu": str(row_cetak.get("Waktu", "")),
            "pembeli": str(row_cetak.get("Pemesan", "Pembeli")),
            "metode": metode_bersih,
            "status": str(row_cetak.get("Status", "Lunas")),
            "items": items_reprint,
            "subtotal_asli": total_cetak,
            "diskon": 0,
            "total": total_cetak,
            "tunai": total_cetak if row_cetak.get("Status") == "Lunas" else 0,
            "kembali": 0,
        }
        tampilkan_struk_thermal_58mm(info_reprint)
    else:
      st.info("Belum ada data pesanan.")
# =====================================================================
# TAB 3: KELOLA KATALOG (TAMBAH, EDIT, HAPUS, RESET STOK) & BELANJA MODAL
# =====================================================================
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
        p_harga = st.number_input("Harga Jual (Rp):", min_value=0, step=5000)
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
            st.success(f"Produk '{p_nama}' ditambahkan!")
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
        edit_harga = c_ed1.number_input(
            "Ubah Harga Jual (Rp):",
            min_value=0,
            value=int(row_edit["Harga_Satuan"]),
            step=5000,
        )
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
                f"A{baris_edit}:C{baris_edit}",
                [[edit_nama.strip(), int(edit_harga), int(edit_stok)]],
                value_input_option="USER_ENTERED",
            )
            st.success(f"Produk '{edit_nama}' berhasil diperbarui!")
            st.rerun()
          else:
            st.warning("Nama produk dan harga tidak boleh kosong.")

        if c_btn_ed2.button("🗑️ Hapus Produk Ini", use_container_width=True):
          ws_katalog.delete_rows(baris_edit)
          st.success(f"Produk '{pilih_edit_prod}' berhasil dihapus!")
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
              f"C2:C{jumlah_baris + 1}",
              nilai_baru,
              value_input_option="USER_ENTERED",
          )
          st.success(
              f"✅ Berhasil! Stok seluruh ({jumlah_baris}) produk diatur ulang"
              f" menjadi {stok_massal} pcs."
          )
          st.rerun()
      else:
        st.info("Katalog masih kosong.")

    if not df_katalog.empty:
      st.markdown("**📋 Daftar Produk Aktif**")
      st.dataframe(
          df_katalog.drop(columns=["Baris_Sheet"], errors="ignore"),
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
      m_nom = st.number_input("Nominal Keluar (Rp):", min_value=0, step=5000)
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
          st.success("Pengeluaran modal berhasil dicatat!")
          st.rerun()
        else:
          st.warning("Keterangan dan nominal wajib diisi.")

    if not df_modal.empty:
      st.dataframe(df_modal.iloc[::-1], use_container_width=True, hide_index=True)
# =====================================================================
# TAB 4: STATISTIK, KEUNTUNGAN BERSIH & DOWNLOAD LAPORAN EXCEL
# =====================================================================
with tab_statistik:
  st.subheader("📊 Statistik Penjualan & Laba Bersih")
  if df.empty:
    st.info("Belum ada data penjualan untuk dianalisis.")
  else:
    df_stat = df.copy()
    df_stat["Tanggal"] = pd.to_datetime(
        df_stat["Waktu"], errors="coerce"
    ).dt.date

    tgl_min = df_stat["Tanggal"].dropna().min()
    tgl_max = df_stat["Tanggal"].dropna().max()
    if pd.notna(tgl_min) and pd.notna(tgl_max):
      c_tgl1, c_tgl2 = st.columns(2)
      mulai_tgl = c_tgl1.date_input("Dari Tanggal:", value=tgl_min)
      sampai_tgl = c_tgl2.date_input("Sampai Tanggal:", value=tgl_max)
      df_stat = df_stat[
          (df_stat["Tanggal"] >= mulai_tgl) & (df_stat["Tanggal"] <= sampai_tgl)
      ]
    else:
      mulai_tgl, sampai_tgl = None, None

    total_omzet = float(df_stat["Harga"].sum())
    omzet_lunas = float(df_stat[df_stat["Status"] == "Lunas"]["Harga"].sum())
    piutang_dp = float(df_stat[df_stat["Status"] != "Lunas"]["Harga"].sum())

    total_modal = 0.0
    df_mod_stat = pd.DataFrame()
    if not df_modal.empty and mulai_tgl and sampai_tgl:
      df_mod_stat = df_modal.copy()
      df_mod_stat["Tanggal"] = pd.to_datetime(
          df_mod_stat["Waktu"], errors="coerce"
      ).dt.date
      df_mod_stat = df_mod_stat[
          (df_mod_stat["Tanggal"] >= mulai_tgl)
          & (df_mod_stat["Tanggal"] <= sampai_tgl)
      ]
      total_modal = float(df_mod_stat["Nominal"].sum())

    laba_bersih = omzet_lunas - total_modal

    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("Total Order", f"{len(df_stat)} Transaksi")
    m2.metric("Total Omzet", f"Rp {total_omzet:,.0f}")
    m3.metric("Kas Masuk (Lunas)", f"Rp {omzet_lunas:,.0f}")
    m4.metric("Belanja Modal", f"Rp {total_modal:,.0f}")
    m5.metric("Keuntungan Bersih", f"Rp {laba_bersih:,.0f}")

    if piutang_dp > 0:
      st.warning(
          f"⏳ Masih ada tagihan DP / Belum Bayar sebesar **Rp {piutang_dp:,.0f}**."
      )

    # Tombol Download Laporan Excel (.xlsx) atau CSV
    df_export_jual = df_stat.drop(
        columns=["Baris_Sheet", "Label_Pilih", "Tanggal"], errors="ignore"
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

    nama_file_dl = f"Laporan_{NAMA_TOKO.replace(' ', '_')}_{mulai_tgl}_sd_{sampai_tgl}"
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
        teks_p = str(r.get("Pesanan", "")).strip()
        if not teks_p:
          continue
        teks_p = re.sub(r"\[Diskon.*?\]", "", teks_p).strip()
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
            lambda x: f"Rp {x:,.0f}"
        )
        st.dataframe(df_produk, use_container_width=True, hide_index=True)
      else:
        st.info("Belum ada rincian produk.")
