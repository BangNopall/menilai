// Penampil PDF di ruang kerja tinjau (modul ES). pdf.js di-vendor di /static/vendor/pdfjs dan dimuat
// dinamis: bila gagal, panel PDF menampilkan pesan biasa dan panel nilai tetap jalan.
//
// Kontrak markup (templates/detail.html): #penampil-pdf[data-src][data-halaman-awal],
// section.butir[data-halaman][data-skor][data-bobot][data-kelas], li[data-kutipan] (bukti).
// API: window.Penampil.lompat(halaman) dan window.Penampil.sorot(kutipan, halamanPetunjuk?).
//
// Kinerja: placeholder setinggi halaman untuk semua halaman, kanvas + lapisan teks hanya untuk halaman
// yang dekat layar (IntersectionObserver), satu render sekaligus, tugas basi dibatalkan saat skala
// berubah, kanvas jauh dilepas. Semua teks dimasukkan lewat textContent, tidak pernah sebagai HTML.

const wadah = document.getElementById("penampil-pdf");
const SKALA_CSS = 96 / 72; // 100% = ukuran cetak di layar
const LANGKAH = [0.5, 0.67, 0.8, 0.9, 1, 1.1, 1.25, 1.5, 1.75, 2, 2.5, 3];
const gerakMinim = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)");
const gulirHalus = () => (gerakMinim && gerakMinim.matches ? "auto" : "smooth");

let pdfjs = null;
let pdf = null;
let hal = [];            // {el, kanvas, lapisan, nomor, w, h, skala, tugas, tl, terlihat}
let zoom = 1;            // zoom tampilan (1 = 100%)
let modeLebar = true;    // ikuti lebar panel
let generasi = 0;        // naik tiap skala berubah: hasil render lama diabaikan
let antre = [];          // pesanan sebelum PDF siap
let sorotTunda = null;   // {nomor, dari, sampai} menunggu lapisan teks
let sorotAktif = null;   // sorotan terakhir: dipasang ulang bila halamannya dirender ulang (zoom)
let kini = 1;
const teksCache = new Map();

const $ = (sel) => document.querySelector(sel);
const alat = $("[data-pdf-alat]");
const status = wadah && wadah.querySelector("[data-pdf-status]");
const inputHal = $("[data-pdf-halaman]");
const totalHal = $("[data-pdf-total]");
const keluaranZoom = $("[data-pdf-zoom]");
const tombolLebar = $("[data-pdf-lebar]");
const inputCari = $("[data-pdf-cari]");
const hasilCari = $("[data-pdf-hasil]");

function pesan(teks, galat) {
  if (!status) return;
  status.textContent = teks;
  status.hidden = !teks;
  status.classList.toggle("galat", !!galat);
}

function gagal(teks) {
  if (alat) alat.hidden = true;
  // tanpa penampil: teks jawaban hasil ekstraksi dibuka, tombol lompat/sorot dimatikan
  Array.prototype.forEach.call(document.querySelectorAll("details.teks-jawaban"), (d) => { d.open = true; });
  Array.prototype.forEach.call(document.querySelectorAll(".ke-halaman"), (b) => { b.hidden = true; });
  Array.prototype.forEach.call(document.querySelectorAll(".bukti-lompat"), (b) => {
    b.disabled = true;
    b.removeAttribute("title");
  });
  if (wadah) {
    Array.prototype.forEach.call(wadah.querySelectorAll(".pdf-lembaran"), (el) => el.remove());
    wadah.classList.add("gagal");
  }
  pesan(teks + " Penilaian tetap bisa dilakukan di panel kanan.", true);
}

// ---- API publik: aman dipanggil sebelum PDF siap (dijalankan setelah siap) ----
window.Penampil = {
  lompat(nomor) {
    nomor = parseInt(nomor, 10);
    if (!(nomor >= 1)) return;
    if (!pdf) { antre.push(() => lompat(nomor)); return; }
    lompat(nomor);
  },
  sorot(kutipan, petunjuk) {
    if (!kutipan) return;
    if (!pdf) { antre.push(() => sorot(String(kutipan), petunjuk)); return; }
    sorot(String(kutipan), petunjuk);
  },
};

// ---- geometri dan skala ----
function lebarTersedia() {
  const lembar = wadah.querySelector(".pdf-lembaran");
  const gaya = lembar ? getComputedStyle(lembar) : null;
  const pad = gaya ? parseFloat(gaya.paddingLeft) + parseFloat(gaya.paddingRight) : 0;
  return Math.max(120, wadah.clientWidth - pad);
}

function zoomLebar() {
  const w = hal.length ? hal[0].w : 612;
  return Math.min(3, Math.max(0.4, lebarTersedia() / (w * SKALA_CSS)));
}

function tampilZoom() {
  if (keluaranZoom) keluaranZoom.textContent = Math.round(zoom * 100) + "%";
  if (tombolLebar) tombolLebar.setAttribute("aria-pressed", modeLebar ? "true" : "false");
}

function aturSkala(z, lebar) {
  const jangkar = hal.length ? posisiBaca() : null;
  const baru = Math.min(3, Math.max(0.4, z));
  modeLebar = !!lebar;
  // skala sama (ResizeObserver awal, laci konsol, koreksi ukuran halaman): ukuran saja, tanpa membatalkan
  // render yang sedang berjalan; generasi hanya naik bila skala benar-benar berubah
  if (Math.abs(baru - zoom) > 1e-4) {
    zoom = baru;
    generasi++;
    hal.forEach((h) => { if (h.tugas) { h.tugas.cancel(); h.tugas = null; } });
  }
  const s = zoom * SKALA_CSS;
  hal.forEach((h) => {
    h.el.style.width = Math.floor(h.w * s) + "px";
    h.el.style.height = Math.floor(h.h * s) + "px";
    h.el.style.setProperty("--scale-factor", String(s));
  });
  tampilZoom();
  if (jangkar) pulihkanPosisi(jangkar);
  jadwalRender();
}

// posisi baca = halaman di atas layar + pecahan, agar zoom tidak melempar pembaca
function posisiBaca() {
  const h = hal[kini - 1];
  if (!h || !h.el.offsetHeight) return null;
  return { nomor: kini, pecahan: (wadah.scrollTop - h.el.offsetTop) / h.el.offsetHeight };
}
function pulihkanPosisi(j) {
  const h = hal[j.nomor - 1];
  if (h) wadah.scrollTop = h.el.offsetTop + j.pecahan * h.el.offsetHeight;
}

// ---- render malas ----
let timerRender = null;
let merender = false;
function jadwalRender() {
  clearTimeout(timerRender);
  timerRender = setTimeout(renderBerikut, 40);
}

async function renderBerikut() {
  if (merender || !pdf) return;
  const s = zoom * SKALA_CSS;
  // halaman terlihat yang belum (atau basi) dirender, terdekat dengan halaman sekarang dulu
  const calon = hal.filter((h) => h.terlihat && h.skala !== s && h.gagal !== s)
    .sort((a, b) => Math.abs(a.nomor - kini) - Math.abs(b.nomor - kini));
  if (!calon.length) return;
  merender = true;
  try {
    await renderHalaman(calon[0]);
  } catch (e) {
    // galat render nyata (bukan pembatalan): tandai halaman ini di skala ini, lanjut ke halaman lain
    calon[0].gagal = s;
  } finally {
    merender = false;
  }
  jadwalRender();
}

async function renderHalaman(h) {
  const gen = generasi;
  const versi = h.versi; // naik bila lepasJauh mengosongkan halaman ini selagi render menunggu
  const basi = () => gen !== generasi || versi !== h.versi;
  const s = zoom * SKALA_CSS;
  const page = await pdf.getPage(h.nomor);
  if (gen !== generasi || !h.terlihat) return;
  const vp = page.getViewport({ scale: s });
  const rasio = Math.min(window.devicePixelRatio || 1, 2);
  const kanvas = document.createElement("canvas");
  kanvas.width = Math.floor(vp.width * rasio);
  kanvas.height = Math.floor(vp.height * rasio);
  kanvas.setAttribute("aria-hidden", "true");
  const tugas = page.render({
    canvasContext: kanvas.getContext("2d", { alpha: false }),
    viewport: vp,
    transform: rasio !== 1 ? [rasio, 0, 0, rasio, 0, 0] : null,
  });
  h.tugas = tugas;
  try {
    await tugas.promise;
  } catch (e) {
    if (e && e.name === "RenderingCancelledException") return; // basi: diganti render baru
    throw e;
  } finally {
    if (h.tugas === tugas) h.tugas = null;
  }
  if (basi()) return;
  h.kanvas.replaceWith(kanvas); // tukar setelah selesai: tidak ada kedipan putih
  h.kanvas = kanvas;
  h.terisi = true;
  // h.skala baru diisi setelah lapisan teks terpasang: setiap keluar lebih awal di bawah ini membuat
  // halaman tetap "belum selesai" sehingga renderBerikut mengulanginya (sorotan/cari butuh lapisan teks)
  const isi = await teksHalaman(h.nomor);
  if (basi()) return;
  const lapisan = document.createElement("div");
  lapisan.className = "textLayer";
  const tl = new pdfjs.TextLayer({ textContentSource: isi.konten, container: lapisan, viewport: vp });
  try {
    await tl.render();
  } catch (e) {
    if (!basi()) h.skala = s; // lapisan teks opsional; kanvas sudah tampil, jangan diulang terus
    return;
  }
  if (basi()) return; // setiap keluar di sini membiarkan h.skala kosong: renderBerikut mengulang
  h.skala = s;
  h.lapisan.replaceWith(lapisan);
  h.lapisan = lapisan;
  h.tl = tl;
  if (sorotTunda && sorotTunda.nomor === h.nomor) terapkanSorot(sorotTunda);
  else if (sorotAktif && sorotAktif.nomor === h.nomor) tandaiSpan(h, sorotAktif);
}

function lepasJauh() {
  // kanvas jauh dari layar dilepas agar laporan panjang tidak menumpuk memori
  hal.forEach((h) => {
    if (h.terlihat || Math.abs(h.nomor - kini) <= 3 || !h.terisi) return;
    if (h.tugas) { h.tugas.cancel(); h.tugas = null; }
    h.kanvas.width = h.kanvas.height = 0; // lepaskan memori kanvas segera
    const kosong = document.createElement("canvas");
    kosong.setAttribute("aria-hidden", "true");
    h.kanvas.replaceWith(kosong);
    h.kanvas = kosong;
    const l = document.createElement("div");
    l.className = "textLayer";
    h.lapisan.replaceWith(l);
    h.lapisan = l;
    h.tl = null;
    h.skala = null;
    h.terisi = false;
    h.versi++; // render yang masih menunggu untuk halaman ini menjadi basi
    h.gagal = null; // galat sementara dicoba lagi saat halaman kembali terlihat
  });
}

// ---- navigasi halaman ----
function lompat(nomor) {
  nomor = Math.min(Math.max(1, nomor), hal.length);
  const h = hal[nomor - 1];
  if (!h) return;
  wadah.scrollTop = h.el.offsetTop - 8;
  perbaruiKini();
}

function perbaruiKini() {
  if (!hal.length) return;
  const garis = wadah.scrollTop + wadah.clientHeight * 0.3;
  let lo = 0, hi = hal.length - 1;
  while (lo < hi) { // halaman terakhir yang tepi atasnya di atas garis baca
    const mid = (lo + hi + 1) >> 1;
    if (hal[mid].el.offsetTop <= garis) lo = mid; else hi = mid - 1;
  }
  kini = lo + 1;
  if (inputHal && document.activeElement !== inputHal) inputHal.value = String(kini);
}

// ---- pencarian teks: abaikan huruf besar/kecil dan spasi (spasi PDF sering tidak sama dengan kutipan) ----
function padat(s) {
  return String(s).normalize("NFKC").toLowerCase().replace(/[‘’]/g, "'")
    .replace(/[“”]/g, '"').replace(/[‐-―]/g, "-").replace(/\s+/g, "");
}

function teksHalaman(nomor) {
  if (!teksCache.has(nomor)) {
    teksCache.set(nomor, pdf.getPage(nomor).then((page) => page.getTextContent()).then((konten) => {
      // urutan item ber-str sama dengan textDivs TextLayer, jadi indeks item = indeks span
      const str = konten.items.filter((it) => it.str !== undefined).map((it) => it.str);
      let gabung = "";
      const peta = [];
      str.forEach((t, k) => {
        const p = padat(t);
        gabung += p;
        for (let i = 0; i < p.length; i++) peta.push(k);
      });
      return { konten, gabung, peta };
    }));
  }
  return teksCache.get(nomor);
}

async function cariSemua(kueri, petunjuk, satu) {
  const q = padat(kueri);
  if (q.length < 3) return [];
  const urut = [];
  const awal = Math.min(Math.max(1, petunjuk || 1), hal.length);
  for (let i = 0; i < hal.length; i++) urut.push(((awal - 1 + i) % hal.length) + 1);
  if (!satu) urut.sort((a, b) => a - b);
  const hasil = [];
  for (const nomor of urut) {
    const isi = await teksHalaman(nomor);
    let i = isi.gabung.indexOf(q);
    while (i !== -1) {
      hasil.push({ nomor, dari: isi.peta[i], sampai: isi.peta[i + q.length - 1] });
      if (satu) return hasil;
      i = isi.gabung.indexOf(q, i + q.length);
    }
  }
  return hasil;
}

// kutipan bukti dari model bisa berpetik, berelipsis, atau panjang: coba utuh, lalu potongan terpanjang
function calonKutipan(k) {
  const bersih = k.trim().replace(/^["'“‘`]+|["'”’`]+$/g, "").trim();
  const potong = bersih.split(/\.{3}|…/).map((s) => s.trim()).filter((s) => padat(s).length >= 3);
  potong.sort((a, b) => b.length - a.length);
  const calon = [bersih].concat(potong);
  if (potong[0] && potong[0].length > 60) calon.push(potong[0].slice(0, 60));
  return calon.filter((c, i) => c && calon.indexOf(c) === i);
}

function hapusSorot() {
  sorotAktif = null;
  Array.prototype.forEach.call(wadah.querySelectorAll(".textLayer .sorot"), (el) => el.classList.remove("sorot"));
}

function tandaiSpan(h, m) {
  const divs = h.tl.textDivs;
  let pertama = null;
  for (let k = m.dari; k <= m.sampai && k < divs.length; k++) {
    divs[k].classList.add("sorot");
    pertama = pertama || divs[k];
  }
  return pertama;
}

function terapkanSorot(m) {
  const h = hal[m.nomor - 1];
  if (!h || !h.tl) { sorotTunda = m; return false; }
  sorotTunda = null;
  hapusSorot();
  sorotAktif = m;
  const pertama = tandaiSpan(h, m);
  if (pertama) {
    const atas = h.el.offsetTop + pertama.offsetTop;
    if (atas < wadah.scrollTop || atas > wadah.scrollTop + wadah.clientHeight * 0.8) {
      wadah.scrollTo({ top: atas - wadah.clientHeight / 3, behavior: gulirHalus() });
    }
  }
  return true;
}

// hanya permintaan sorot/cari terbaru yang boleh menerapkan hasilnya (pencarian bisa lambat)
let tokenSorot = 0;

async function sorot(kutipan, petunjuk) {
  const token = ++tokenSorot;
  const p = parseInt(petunjuk, 10) || kini;
  for (const c of calonKutipan(kutipan)) {
    const [m] = await cariSemua(c, p, true);
    if (token !== tokenSorot) return false;
    if (m) {
      if (m.nomor !== kini || !hal[m.nomor - 1].tl) lompat(m.nomor);
      terapkanSorot(m);
      pesanCari("Bukti ditemukan di halaman " + m.nomor + ".");
      return true;
    }
  }
  hapusSorot();
  sorotTunda = null;
  if (p) lompat(p);
  pesanCari("Kutipan bukti tidak ditemukan persis di PDF" + (p ? "; menampilkan halaman " + p + "." : "."));
  return false;
}

function pesanCari(t) { if (hasilCari) hasilCari.textContent = t; }

// ---- coretan margin: skor ditulis di pinggir halaman tempat jawaban berada ----
function pasangCoretan() {
  const sec = Array.prototype.slice.call(document.querySelectorAll("section.butir[data-halaman]"));
  sec.forEach((s) => {
    const h = hal[parseInt(s.dataset.halaman, 10) - 1];
    if (!h) return;
    let margin = h.el.querySelector(".coretan-margin");
    if (!margin) {
      margin = document.createElement("div");
      margin.className = "coretan-margin";
      h.el.appendChild(margin);
    }
    const judul = s.querySelector("h2 .id");
    const id = judul ? judul.textContent.trim() : s.id.replace(/^b-/, "");
    const b = document.createElement("button");
    b.type = "button";
    b.className = "coretan";
    b.dataset.untuk = s.id;
    b.dataset.kelas = s.dataset.kelas || "";
    const angka = document.createElement("span");
    angka.className = "coretan-angka";
    angka.textContent = s.dataset.skor || "–";
    const label = document.createElement("span");
    label.className = "coretan-label";
    label.textContent = id + " / " + (s.dataset.bobot || "?");
    b.append(angka, label);
    const kataStatus = { perlu_dicek: "perlu dicek", override: "override", menunggu: "menunggu",
      kosong: "belum dinilai", gagal: "gagal", otomatis: "otomatis" }[s.dataset.kelas] || "";
    b.setAttribute("aria-label", "Butir " + id + ": skor " + (s.dataset.skor || "belum ada") +
      " dari " + (s.dataset.bobot || "?") + (kataStatus ? ", " + kataStatus : "") + ". Buka penilaiannya.");
    b.addEventListener("click", () => {
      s.scrollIntoView({ behavior: gulirHalus(), block: "start" });
      s.focus({ preventScroll: true });
      if (history.replaceState) history.replaceState(null, "", "#" + s.id);
    });
    margin.appendChild(b);
  });
}

function tandaiAktif(sec) {
  Array.prototype.forEach.call(wadah.querySelectorAll(".coretan"), (b) => {
    if (sec && b.dataset.untuk === sec.id) b.setAttribute("aria-current", "true");
    else b.removeAttribute("aria-current");
  });
}

// ---- panel nilai -> penampil ----
let butirAktif = null;
function ikutiButir(sec, paksa) {
  if (!sec) return;
  const nomor = parseInt(sec.dataset.halaman, 10);
  const baru = sec !== butirAktif;
  butirAktif = sec;
  tandaiAktif(sec);
  if (!nomor) return;
  // fokus berpindah di dalam butir yang sama, atau halaman sudah tampil: jangan menggeser bacaan
  if (paksa || (baru && nomor !== kini)) window.Penampil.lompat(nomor);
}

document.addEventListener("focusin", (e) => {
  const sec = e.target.closest && e.target.closest("section.butir[data-butir]");
  if (sec) ikutiButir(sec, false);
});
document.addEventListener("click", (e) => {
  const t = e.target;
  if (!t.closest) return;
  const ke = t.closest("[data-ke-halaman]");
  if (ke) { ikutiButir(ke.closest("section.butir"), true); window.Penampil.lompat(ke.dataset.keHalaman); return; }
  const li = t.closest(".bukti-lompat") && t.closest("li[data-kutipan]");
  if (li) {
    const sec = li.closest("section.butir");
    window.Penampil.sorot(li.getAttribute("data-kutipan"), sec && sec.dataset.halaman);
    return;
  }
  const sec = t.closest("section.butir[data-butir]");
  if (sec && !t.closest("a, button, input, textarea, select, label, summary")) ikutiButir(sec, false);
});

// ---- alat ----
function pasangAlat() {
  const klik = (sel, fn) => { const b = $(sel); if (b) b.addEventListener("click", fn); };
  klik("[data-pdf-sebelum]", () => lompat(kini - 1));
  klik("[data-pdf-berikut]", () => lompat(kini + 1));
  const langkah = (arah) => {
    // langkah berikutnya minimal 3% dari zoom sekarang (zoom "lebar" 0.668 tidak boleh naik ke 0.67)
    const naik = LANGKAH.find((z) => z > zoom * 1.03) || LANGKAH[LANGKAH.length - 1];
    const turun = LANGKAH.slice().reverse().find((z) => z < zoom / 1.03) || LANGKAH[0];
    aturSkala(arah > 0 ? naik : turun, false);
  };
  klik("[data-pdf-zoom-masuk]", () => langkah(1));
  klik("[data-pdf-zoom-keluar]", () => langkah(-1));
  klik("[data-pdf-lebar]", () => aturSkala(zoomLebar(), true));
  if (inputHal) {
    inputHal.max = String(hal.length);
    inputHal.addEventListener("change", () => lompat(parseInt(inputHal.value, 10) || 1));
    inputHal.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); lompat(parseInt(inputHal.value, 10) || 1); } });
    inputHal.addEventListener("blur", () => { inputHal.value = String(kini); });
  }
  if (totalHal) totalHal.textContent = "/ " + hal.length;
  wadah.addEventListener("keydown", (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.key === "+" || e.key === "=") { e.preventDefault(); langkah(1); }
    else if (e.key === "-") { e.preventDefault(); langkah(-1); }
  });

  const form = $("[data-pdf-cari-form]");
  let temuan = Promise.resolve([]), ke = -1, kueriLama = "";
  if (form && inputCari) {
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const q = inputCari.value;
      if (padat(q).length < 3) { pesanCari("Ketik minimal 3 huruf."); return; }
      // satu janji per kueri: Enter berulang selama pencarian berjalan menunggu hasil yang sama
      if (q !== kueriLama) { kueriLama = q; temuan = cariSemua(q, 1, false); ke = -1; pesanCari("Mencari..."); }
      const token = ++tokenSorot;
      const daftar = await temuan;
      if (q !== kueriLama || token !== tokenSorot) return; // kueri atau permintaan sudah diganti
      if (!daftar.length) { hapusSorot(); pesanCari("Tidak ditemukan."); return; }
      ke = (ke + 1) % daftar.length;
      const m = daftar[ke];
      if (m.nomor !== kini || !hal[m.nomor - 1].tl) lompat(m.nomor);
      terapkanSorot(m);
      pesanCari((ke + 1) + " dari " + daftar.length + " (hal. " + m.nomor + ")");
    });
    inputCari.addEventListener("input", () => { if (!inputCari.value) { hapusSorot(); pesanCari(""); kueriLama = ""; } });
  }
}

// ---- pembagi panel: seret atau panah kiri/kanan ----
function pasangPembagi() {
  const pembagi = $("[data-pembagi]");
  const tinjau = $("[data-tinjau]");
  if (!pembagi || !tinjau) return;
  const MIN = 25, MAKS = 75, KUNCI = "menilai.lebarPdf";
  const atur = (v, simpan) => {
    v = Math.round(Math.min(MAKS, Math.max(MIN, v)));
    tinjau.style.setProperty("--lebar-pdf", v + "%");
    pembagi.setAttribute("aria-valuenow", String(v));
    pembagi.setAttribute("aria-valuetext", "PDF " + v + "% lebar ruang kerja");
    if (simpan) { try { localStorage.setItem(KUNCI, String(v)); } catch (e) { /* penyimpanan diblokir: abaikan */ } }
  };
  let awal = parseFloat(pembagi.getAttribute("aria-valuenow")) || 55;
  try { awal = parseFloat(localStorage.getItem(KUNCI)) || awal; } catch (e) { /* tanpa penyimpanan: bawaan */ }
  atur(awal, false);
  pembagi.addEventListener("keydown", (e) => {
    const v = parseFloat(pembagi.getAttribute("aria-valuenow")) || 55;
    const d = e.shiftKey ? 10 : 2;
    if (e.key === "ArrowLeft") atur(v - d, true);
    else if (e.key === "ArrowRight") atur(v + d, true);
    else if (e.key === "Home") atur(MIN, true);
    else if (e.key === "End") atur(MAKS, true);
    else return;
    e.preventDefault();
  });
  pembagi.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    e.preventDefault();
    pembagi.setPointerCapture(e.pointerId);
    pembagi.classList.add("diseret");
    const kotak = tinjau.getBoundingClientRect();
    const gerak = (ev) => atur(((ev.clientX - kotak.left) / kotak.width) * 100, false);
    const lepas = () => {
      pembagi.classList.remove("diseret");
      pembagi.removeEventListener("pointermove", gerak);
      atur(parseFloat(pembagi.getAttribute("aria-valuenow")), true);
    };
    pembagi.addEventListener("pointermove", gerak);
    pembagi.addEventListener("pointerup", lepas, { once: true });
    pembagi.addEventListener("pointercancel", lepas, { once: true });
  });
}

// ---- mulai ----
async function alasanServer(url) {
  try {
    const r = await fetch(url, { headers: { Range: "bytes=0-0", Accept: "application/json" } });
    if (r.ok) return "";
    const d = await r.json();
    return d && typeof d.alasan === "string" ? d.alasan : "";
  } catch (e) {
    return "";
  }
}

async function mulai() {
  if (!wadah || !wadah.dataset.src) return;
  pasangPembagi();
  try {
    pdfjs = await import("/static/vendor/pdfjs/pdf.min.mjs");
    pdfjs.GlobalWorkerOptions.workerSrc = "/static/vendor/pdfjs/pdf.worker.min.mjs";
  } catch (e) {
    gagal("Pustaka penampil PDF tidak bisa dimuat.");
    return;
  }
  let dok;
  try {
    dok = await pdfjs.getDocument({ url: wadah.dataset.src, useWasm: false, enableXfa: false }).promise;
  } catch (e) {
    const alasan = await alasanServer(wadah.dataset.src);
    gagal("PDF tidak bisa dibuka" + (alasan ? ": " + alasan + "." : "."));
    return;
  }
  const p1 = await dok.getPage(1);
  const vp1 = p1.getViewport({ scale: 1 });
  const lembaran = document.createElement("div");
  lembaran.className = "pdf-lembaran";
  hal = [];
  for (let i = 1; i <= dok.numPages; i++) {
    const el = document.createElement("div");
    el.className = "pdf-halaman";
    el.dataset.nomor = String(i);
    el.setAttribute("role", "group");
    el.setAttribute("aria-label", "Halaman " + i + " dari " + dok.numPages);
    const kanvas = document.createElement("canvas");
    kanvas.setAttribute("aria-hidden", "true");
    const lapisan = document.createElement("div");
    lapisan.className = "textLayer";
    const no = document.createElement("span");
    no.className = "pdf-nomor";
    no.setAttribute("aria-hidden", "true");
    no.textContent = String(i);
    el.append(kanvas, lapisan, no);
    lembaran.appendChild(el);
    // ukuran halaman lain diperkirakan sama dengan halaman 1, lalu dikoreksi tanpa menunggu render
    hal.push({ el, kanvas, lapisan, nomor: i, w: vp1.width, h: vp1.height, skala: null, tugas: null, tl: null, terlihat: false, terisi: false, versi: 0, gagal: null });
  }
  pdf = dok;
  wadah.appendChild(lembaran);
  pesan("");
  if (alat) alat.hidden = false;
  aturSkala(zoomLebar(), true);
  pasangCoretan();
  pasangAlat();

  const io = new IntersectionObserver((entri) => {
    entri.forEach((en) => {
      const h = hal[parseInt(en.target.dataset.nomor, 10) - 1];
      if (en.isIntersecting && !h.terlihat) h.gagal = null; // masuk layar lagi: galat sementara dicoba ulang
      h.terlihat = en.isIntersecting;
    });
    lepasJauh();
    jadwalRender();
  }, { root: wadah, rootMargin: "60% 0px" });
  hal.forEach((h) => io.observe(h.el));

  let rafGulir = 0;
  wadah.addEventListener("scroll", () => {
    if (rafGulir) return;
    rafGulir = requestAnimationFrame(() => { rafGulir = 0; perbaruiKini(); });
  }, { passive: true });

  let timerUkur = null;
  new ResizeObserver(() => {
    clearTimeout(timerUkur);
    timerUkur = setTimeout(() => { if (modeLebar) aturSkala(zoomLebar(), true); }, 150);
  }).observe(wadah);

  // ukuran asli tiap halaman (halaman campuran potret/lanskap) dikoreksi di latar
  (async () => {
    for (let i = 2; i <= dok.numPages; i++) {
      const v = (await dok.getPage(i)).getViewport({ scale: 1 });
      const h = hal[i - 1];
      if (Math.abs(v.width - h.w) > 0.5 || Math.abs(v.height - h.h) > 0.5) {
        h.w = v.width; h.h = v.height;
        aturSkala(zoom, modeLebar);
      }
    }
  })().catch(() => {});

  // halaman awal: butir di hash (#b-...) bila ada, selain itu data-halaman-awal
  const target = location.hash && document.getElementById(location.hash.slice(1));
  const awal = (target && target.dataset && target.dataset.halaman) || wadah.dataset.halamanAwal || 1;
  lompat(parseInt(awal, 10) || 1);
  if (target && target.matches && target.matches("section.butir")) { butirAktif = target; tandaiAktif(target); }
  const tunda = antre;
  antre = [];
  tunda.forEach((fn) => fn());
}

mulai().catch(() => gagal("Penampil PDF berhenti karena galat."));

