// Palet perintah / pencarian global: Ctrl+K (Cmd+K di Mac) atau tombol "Cari" di bilah kiri.
// Mencari lewat GET /api/cari?q= (routes/cari.py): laporan (NIM, nama, berkas), butir, modul, aksi.
//
// Aksesibilitas: dialog modal (role=dialog, aria-modal, latar .kerangka diberi inert), kolom isian
// role=combobox yang menunjuk opsi aktif lewat aria-activedescendant, hasil dalam listbox berkelompok
// (role=group berjudul). Fokus tetap di kolom isian; Escape menutup dan fokus kembali ke asalnya.
// Selama palet terbuka, SEMUA keydown dihentikan di fase capture window (paling awal) sehingga pintasan
// halaman (j/k/n detail, Enter/s/q tinjau, ` konsol) tidak ikut menyala; ketikan tetap masuk ke kolom
// karena aksi bawaannya tidak dibatalkan. Semua teks dari server dimasukkan lewat textContent.
(function () {
  "use strict";
  var JUDUL = { laporan: "Laporan", butir: "Butir rubrik", modul: "Modul", aksi: "Aksi" };
  var URUTAN = ["laporan", "butir", "modul", "aksi"];
  var JEDA = 150;   // ms debounce ketikan
  var MAKS = 80;    // panjang kueri maksimum (sama dengan server)

  var kerangka = document.querySelector(".kerangka");
  var tombol = document.querySelector("[data-palet-buka]");
  var latar = null, dialog, input, daftar, status;
  var hasil = [], opsi = [], aktif = -1, kembali = null, terbuka = false;
  var timer = 0, urut = 0, pengendali = null;
  // menunggu: daftar di layar belum mencerminkan isi kolom (debounce/fetch tertunda).
  // enterTunda: Enter ditekan saat menunggu -> dijalankan pada hasil baru, bukan pada pilihan basi.
  var menunggu = false, enterTunda = false;

  if (tombol && /Mac|iPhone|iPad/.test(navigator.platform || "")) {
    var kbd = tombol.querySelector("kbd");
    if (kbd) kbd.textContent = "⌘K";
  }

  function el(tag, kelas, teks) {
    var e = document.createElement(tag);
    if (kelas) e.className = kelas;
    if (teks != null) e.textContent = teks;
    return e;
  }

  function bangun() {
    latar = el("div", "palet-latar");
    latar.hidden = true;
    dialog = el("div", "palet");
    dialog.id = "palet";
    dialog.setAttribute("role", "dialog");
    dialog.setAttribute("aria-modal", "true");
    dialog.setAttribute("aria-labelledby", "palet-judul");
    var judul = el("h2", "visually-hidden", "Cari dan jalankan");
    judul.id = "palet-judul";
    var label = el("label", "visually-hidden", "Cari NIM, nama, berkas, butir, atau perintah");
    label.htmlFor = "palet-kueri";
    input = el("input", "palet-kueri");
    input.id = "palet-kueri";
    input.type = "text";
    input.autocomplete = "off";
    input.spellcheck = false;
    input.maxLength = MAKS;
    input.placeholder = "Cari NIM, nama, butir, atau perintah";
    input.setAttribute("role", "combobox");
    input.setAttribute("aria-autocomplete", "list");
    input.setAttribute("aria-controls", "palet-daftar");
    input.setAttribute("aria-expanded", "false");
    daftar = el("div", "palet-daftar");
    daftar.id = "palet-daftar";
    daftar.setAttribute("role", "listbox");
    daftar.setAttribute("aria-label", "Hasil pencarian");
    status = el("p", "palet-status");
    status.setAttribute("role", "status");
    var kaki = el("p", "palet-kaki kecil redup");
    [["↑↓", " pilih"], ["Enter", " buka"], ["Esc", " tutup"]].forEach(function (p, i) {
      if (i) kaki.appendChild(document.createTextNode(" · "));
      kaki.appendChild(el("kbd", null, p[0]));
      kaki.appendChild(document.createTextNode(p[1]));
    });
    dialog.append(judul, label, input, status, daftar, kaki);
    latar.appendChild(dialog);
    document.body.appendChild(latar);

    input.addEventListener("input", function () {
      menunggu = true;
      enterTunda = false;
      clearTimeout(timer);
      timer = setTimeout(muat, JEDA);
    });
    latar.addEventListener("mousedown", function (e) { if (e.target === latar) tutup(true); });
    daftar.addEventListener("mousemove", function (e) {
      var o = e.target.closest && e.target.closest('[role="option"]');
      if (o && opsi.indexOf(o) !== aktif) pilih(opsi.indexOf(o), false);
    });
    daftar.addEventListener("mousedown", function (e) { e.preventDefault(); }); // fokus tetap di kolom isian
    daftar.addEventListener("click", function (e) {
      var o = e.target.closest && e.target.closest('[role="option"]');
      if (o) pergi(opsi.indexOf(o));
    });
  }

  function buka() {
    if (terbuka) return;
    if (!latar) bangun();
    kembali = document.activeElement;
    terbuka = true;
    latar.hidden = false;
    if (kerangka) kerangka.inert = true;
    if (tombol) tombol.setAttribute("aria-expanded", "true");
    input.value = "";
    tampilkan([], "");
    muat();
    input.focus();
  }

  function tutup(pulihkan) {
    if (!terbuka) return;
    terbuka = false;
    clearTimeout(timer);
    timer = 0;
    menunggu = enterTunda = false;
    if (pengendali) pengendali.abort();
    latar.hidden = true;
    if (kerangka) kerangka.inert = false;
    if (tombol) tombol.setAttribute("aria-expanded", "false");
    if (pulihkan && kembali && kembali.focus && document.contains(kembali)) kembali.focus();
    kembali = null;
  }

  function muat() {
    var q = input.value.trim().slice(0, MAKS);
    var nomor = ++urut;
    clearTimeout(timer);
    timer = 0;
    menunggu = true;
    if (pengendali) pengendali.abort();
    pengendali = window.AbortController ? new AbortController() : null;
    fetch("/api/cari?q=" + encodeURIComponent(q), {
      headers: { Accept: "application/json" }, signal: pengendali ? pengendali.signal : undefined,
    }).then(function (r) {
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.json();
    }).then(function (data) {
      if (nomor !== urut || !terbuka) return;  // jawaban basi: kueri sudah berganti
      menunggu = false;
      tampilkan(Array.isArray(data) ? data : [], q);
      if (enterTunda) { enterTunda = false; if (aktif >= 0) pergi(aktif); }
    }).catch(function (e) {
      if (e && e.name === "AbortError") return;
      if (nomor !== urut || !terbuka) return;
      menunggu = enterTunda = false;
      tampilkan([], q);
      status.textContent = "Pencarian gagal dihubungi. Coba lagi.";
    });
  }

  function tampilkan(data, q) {
    hasil = [];
    URUTAN.forEach(function (j) {
      data.forEach(function (h) { if (h && h.jenis === j && typeof h.href === "string") hasil.push(h); });
    });
    while (daftar.firstChild) daftar.removeChild(daftar.firstChild);
    opsi = [];
    aktif = -1;
    URUTAN.forEach(function (j, gi) {
      var anggota = hasil.filter(function (h) { return h.jenis === j; });
      if (!anggota.length) return;
      var grup = el("div", "palet-grup");
      grup.setAttribute("role", "group");
      grup.setAttribute("aria-labelledby", "palet-g" + gi);
      var kepala = el("div", "palet-grup-judul", !q && j === "aksi" ? "Saran" : JUDUL[j]);
      kepala.id = "palet-g" + gi;
      kepala.setAttribute("role", "presentation");
      grup.appendChild(kepala);
      anggota.forEach(function (h) {
        var o = el("div", "palet-opsi", String(h.label || h.href));
        o.id = "palet-o" + opsi.length;
        o.setAttribute("role", "option");
        o.setAttribute("aria-selected", "false");
        o.dataset.jenis = j;
        opsi.push(o);
        grup.appendChild(o);
      });
      daftar.appendChild(grup);
    });
    input.setAttribute("aria-expanded", opsi.length ? "true" : "false");
    daftar.hidden = !opsi.length;
    // jumlah hasil hanya untuk pembaca layar; pesan kosong/galat tampil untuk semua
    status.classList.toggle("visually-hidden", opsi.length > 0);
    if (opsi.length) {
      status.textContent = q ? opsi.length + " hasil" : "";
      pilih(0, false);
    } else {
      input.removeAttribute("aria-activedescendant");
      status.textContent = q ? "Tidak ada hasil untuk “" + q + "”. Coba NIM, nama, atau butir." : "";
    }
  }

  function pilih(i, gulir) {
    if (!opsi.length) return;
    i = (i + opsi.length) % opsi.length;
    if (aktif >= 0 && opsi[aktif]) opsi[aktif].setAttribute("aria-selected", "false");
    aktif = i;
    opsi[i].setAttribute("aria-selected", "true");
    input.setAttribute("aria-activedescendant", opsi[i].id);
    if (gulir !== false) opsi[i].scrollIntoView({ block: "nearest" });
  }

  function pergi(i) {
    var h = hasil[i];
    if (!h) return;
    tutup(false);
    location.assign(h.href);
  }

  // Fase capture di window: berjalan sebelum pendengar document mana pun (termasuk capture konsol.js).
  window.addEventListener("keydown", function (e) {
    var tombolK = (e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && (e.key === "k" || e.key === "K");
    if (!terbuka) {
      // di dalam terminal xterm Ctrl+K milik terminal, bukan palet
      var diXterm = e.target && e.target.closest && e.target.closest(".xterm");
      if (tombolK && !e.isComposing && !diXterm) {
        e.preventDefault();
        e.stopPropagation();
        buka();
      }
      return;
    }
    e.stopPropagation();          // pintasan halaman diam selama palet terbuka
    if (e.isComposing) return;    // IME: biarkan Enter/panah memilih kandidat
    if (tombolK || e.key === "Escape") { e.preventDefault(); tutup(true); }
    else if (e.key === "ArrowDown") { e.preventDefault(); pilih(aktif + 1); }
    else if (e.key === "ArrowUp") { e.preventDefault(); pilih(aktif - 1); }
    else if (e.key === "Enter") {
      e.preventDefault();
      if (menunggu) { enterTunda = true; if (timer) muat(); }  // debounce dipercepat; buka setelah hasil tiba
      else if (aktif >= 0) pergi(aktif);
    }
    else if (e.key === "Tab") { e.preventDefault(); input.focus(); }  // satu-satunya isian: fokus terkunci
  }, true);
  // jaring pengaman fokus (mis. peramban tanpa inert): fokus yang keluar dari dialog dikembalikan
  document.addEventListener("focusin", function (e) {
    if (terbuka && dialog && !dialog.contains(e.target)) input.focus();
  });

  if (tombol) {
    tombol.addEventListener("click", function () { if (terbuka) tutup(true); else buka(); });
  }
  window.addEventListener("pageshow", function (e) { if (e.persisted) tutup(false); }); // kembali lewat riwayat
})();
