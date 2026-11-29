// JS vanila tanpa dependensi: progres SSE, strip ringkasan + panel log, pencarian, konfirmasi.
// Semua teks dari server/log dimasukkan lewat textContent (tidak pernah sebagai HTML).
(function () {
  var strip = document.querySelector(".strip-ringkasan");
  var panel = document.querySelector(".panel-log[data-log-url]");

  // ---- panel log: tombol "Hanya error" ----
  var daftar = panel && panel.querySelector("[data-log-daftar]");
  var tombolErr = panel && panel.querySelector("[data-hanya-error]");
  var jumlah = panel && panel.querySelector("[data-log-jumlah]");
  var teksJumlah = function () {
    if (!daftar || !jumlah) return;
    var semua = daftar.querySelectorAll("li").length;
    var err = daftar.querySelectorAll('li[data-level="error"]').length;
    if (!semua) jumlah.textContent = "Tidak ada peringatan atau galat.";
    else if (daftar.classList.contains("hanya-error")) jumlah.textContent = err ? err + " galat terakhir" : "Tidak ada galat; hanya peringatan.";
    else jumlah.textContent = semua + " peringatan/galat terakhir";
  };
  if (tombolErr && daftar) {
    tombolErr.hidden = false;
    tombolErr.addEventListener("click", function () {
      var aktif = tombolErr.getAttribute("aria-pressed") !== "true";
      tombolErr.setAttribute("aria-pressed", aktif ? "true" : "false");
      daftar.classList.toggle("hanya-error", aktif);
      teksJumlah();
    });
  }

  // ---- penyegaran log selama batch berjalan ----
  var perbaruiLog = function (d) {
    if (!d || !d.ringkasan) return;
    var r = d.ringkasan;
    if (strip) {
      var dd = strip.querySelector('[data-angka="error"]');
      if (dd) {
        dd.textContent = String(r.error);
        dd.removeAttribute("title");
        dd.parentNode.setAttribute("data-tindakan", String(r.error));
      }
    }
    if (!panel) return;
    var ringkas = panel.querySelector("[data-log-ringkas]");
    if (ringkas) ringkas.textContent = r.panggilan + " panggilan, " + r.cache_hit + " dari cache, " + r.retry + " ulang, " + r.error + " galat";
    Array.prototype.forEach.call(panel.querySelectorAll("[data-log-n]"), function (el) {
      var k = el.getAttribute("data-log-n");
      if (!(k in r)) return;
      el.textContent = k === "durasi_ms" ? (r[k] / 1000).toFixed(1) + " d" : String(r[k]);
    });
    if (!daftar || !d.event || !d.baris) return;
    var masalah = [];
    d.event.forEach(function (e, i) {
      if (e && (e.level === "warn" || e.level === "error")) masalah.push({ level: e.level, baris: d.baris[i] });
    });
    masalah = masalah.slice(-20);
    daftar.textContent = "";
    masalah.forEach(function (m) {
      var li = document.createElement("li");
      li.setAttribute("data-level", m.level);
      var code = document.createElement("code");
      code.textContent = String(m.baris);
      li.appendChild(code);
      daftar.appendChild(li);
    });
    teksJumlah();
  };
  var timerLog = null;
  var muatLog = function () {
    if (!strip || !strip.dataset.logUrl || !window.fetch) return;
    fetch(strip.dataset.logUrl + "?tail=1000", { headers: { Accept: "application/json" } })
      .then(function (res) { return res.ok ? res.json() : null; })
      .then(perbaruiLog)
      .catch(function () { /* log belum ada atau jaringan putus: diam, coba lagi di putaran berikut */ });
  };
  var hentiLog = function () { if (timerLog) { clearInterval(timerLog); timerLog = null; } };

  // ---- progres SSE: memperbarui strip tanpa memuat ulang sampai `selesai` ----
  var box = document.getElementById("progres");
  if (box && box.dataset.url && window.EventSource) {
    var bar = document.getElementById("bar");
    var teks = document.getElementById("teks-progres");
    var es = new EventSource(box.dataset.url);
    var set = function (d) {
      bar.max = d.total || 1;
      bar.value = d.done;
      teks.textContent = d.done + "/" + d.total + " butir";
    };
    es.onmessage = function (e) { set(JSON.parse(e.data)); };
    es.addEventListener("selesai", function (e) { es.close(); hentiLog(); set(JSON.parse(e.data)); location.reload(); });
    es.addEventListener("gagal", function (e) {
      es.close();
      hentiLog();
      var d = JSON.parse(e.data);
      teks.textContent = "Gagal: " + d.pesan;
      box.classList.add("gagal");
      muatLog();
    });
    timerLog = setInterval(muatLog, 5000);
  }

  document.addEventListener("click", function (e) {
    var t = e.target.closest("[data-konfirmasi]");
    if (t && !window.confirm(t.dataset.konfirmasi)) e.preventDefault();
  });
})();

// Pencarian tabel batch: saring baris di sisi klien atas data-cari (nim + nama + berkas, huruf kecil).
// Bekerja di atas hasil filter server (?perlu_dicek, ?masalah) karena hanya menyembunyikan baris yang ada.
(function () {
  var wadah = document.querySelector("[data-cari-wadah]");
  if (!wadah) return;
  var input = wadah.querySelector('input[type="search"]');
  var hasil = wadah.querySelector("[data-hasil-cari]");
  var baris = Array.prototype.slice.call(document.querySelectorAll("tr[data-cari]"));
  var kosong = document.querySelector("[data-kosong-cari]");
  if (!input || !baris.length) return;
  wadah.hidden = false;
  var saring = function () {
    var kata = input.value.toLowerCase().split(/\s+/).filter(Boolean);
    var n = 0;
    baris.forEach(function (tr) {
      var isi = tr.getAttribute("data-cari") || "";
      var cocok = kata.every(function (k) { return isi.indexOf(k) !== -1; });
      tr.hidden = !cocok;
      if (cocok) n++;
    });
    if (kosong) kosong.hidden = n > 0;
    if (hasil) hasil.textContent = kata.length ? n + " dari " + baris.length + " laporan cocok" : "";
  };
  var tunda = null;
  input.addEventListener("input", function () { clearTimeout(tunda); tunda = setTimeout(saring, 120); });
  var hapus = document.querySelector("[data-hapus-cari]");
  if (hapus) hapus.addEventListener("click", function () { input.value = ""; saring(); input.focus(); });
  if (input.value) saring(); // nilai dipulihkan peramban saat kembali ke halaman
})();

// Form unggah (peningkatan progresif): daftar berkas terpilih dan kolom "Model lain".
(function () {
  var form = document.querySelector("[data-form-unggah]");
  if (!form) return;

  var pilih = form.querySelector("[data-pilih-model]");
  var lain = form.querySelector("[data-model-lain]");
  if (pilih && lain) {
    var sinkron = function () {
      var aktif = pilih.options[pilih.selectedIndex].text.indexOf("Model lain") === 0;
      lain.hidden = !aktif;
      lain.querySelector("input").required = aktif;
    };
    pilih.addEventListener("change", sinkron);
    sinkron();
  }

  var input = form.querySelector('input[type="file"]');
  var daftar = form.querySelector("[data-daftar-berkas]");
  var zona = form.querySelector(".dropzone");
  if (!input || !daftar || !window.DataTransfer) return;

  var ukuran = function (n) {
    return n >= 1048576 ? (n / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(n / 1024)) + " KB";
  };
  var berkas = [];
  var sah = function (f) { return /\.(pdf|docx)$/i.test(f.name); };
  var sinkronInput = function () {
    var dt = new DataTransfer();
    berkas.forEach(function (f) { dt.items.add(f); });
    input.files = dt.files;
  };
  var gambar = function (pesan) {
    daftar.textContent = "";
    if (!berkas.length) { daftar.textContent = pesan || ""; return; }
    var p = document.createElement("p");
    p.className = "jumlah";
    p.textContent = berkas.length + " berkas dipilih";
    var ul = document.createElement("ul");
    berkas.forEach(function (f, i) {
      var li = document.createElement("li");
      var nama = document.createElement("span"); nama.className = "nama"; nama.textContent = f.name;
      var uk = document.createElement("span"); uk.className = "ukuran"; uk.textContent = ukuran(f.size);
      var b = document.createElement("button");
      b.type = "button"; b.textContent = "Hapus";
      b.setAttribute("aria-label", "Hapus " + f.name);
      b.addEventListener("click", function () {
        berkas.splice(i, 1);
        sinkronInput();
        gambar("Berkas dihapus.");
        input.focus();
      });
      li.appendChild(nama); li.appendChild(uk); li.appendChild(b); ul.appendChild(li);
    });
    daftar.appendChild(p); daftar.appendChild(ul);
  };
  var tambah = function (baru) {
    Array.prototype.forEach.call(baru, function (f) {
      var ada = berkas.some(function (x) { return x.name === f.name && x.size === f.size && x.lastModified === f.lastModified; });
      if (sah(f) && !ada) berkas.push(f);
    });
    sinkronInput();
    gambar();
  };
  input.addEventListener("change", function () {
    var terpilih = Array.prototype.slice.call(input.files);
    berkas = [];
    tambah(terpilih);
  });
  if (zona) {
    ["dragenter", "dragover"].forEach(function (n) {
      zona.addEventListener(n, function (e) { e.preventDefault(); zona.classList.add("seret"); });
    });
    ["dragleave", "drop"].forEach(function (n) {
      zona.addEventListener(n, function () { zona.classList.remove("seret"); });
    });
    zona.addEventListener("drop", function (e) {
      e.preventDefault();
      if (e.dataTransfer && e.dataTransfer.files.length) tambah(e.dataTransfer.files);
    });
  }
  form.addEventListener("reset", function () { berkas = []; gambar(); });
})();

// Halaman detail laporan: alur tinjau cepat.
// j/k = butir berikut/sebelumnya, n = laporan berikutnya; tautan "Butir perlu dicek berikutnya"
// melompat ke section[data-perlu] setelah posisi sekarang (berputar ke awal). Tidak menyisipkan HTML.
(function () {
  var butir = Array.prototype.slice.call(document.querySelectorAll("section.butir[data-butir]"));
  if (!butir.length) return;
  var bilah = document.querySelector(".bilah-tinjau");
  var gerakMinim = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)");
  var SELISIH = 8; // px: section dianggap "sudah di atas" bila tepinya sedekat ini dengan batas atas

  function abaikanPintasan(e) {
    if (e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey) return true;
    var t = e.target;
    if (!t || !t.tagName) return false;
    return t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName);
  }

  // Posisi sekarang: section yang memuat fokus; bila tidak ada, section pertama yang masih terlihat
  // di bagian atas layar. `diAtas` = tepi atasnya sudah di (atau melewati) batas atas layar.
  var posisi = function () {
    var aktif = document.activeElement;
    for (var i = 0; i < butir.length; i++) {
      if (butir[i] === aktif || butir[i].contains(aktif)) return { i: i, diAtas: true };
    }
    for (var j = 0; j < butir.length; j++) {
      var r = butir[j].getBoundingClientRect();
      if (r.bottom > SELISIH * 4) return { i: j, diAtas: r.top <= SELISIH };
    }
    return { i: butir.length - 1, diAtas: true };
  };

  var pergi = function (sec) {
    if (!sec) return;
    sec.scrollIntoView({ behavior: gerakMinim && gerakMinim.matches ? "auto" : "smooth", block: "start" });
    sec.focus({ preventScroll: true });
    if (history.replaceState) history.replaceState(null, "", "#" + sec.id);
  };

  var berikut = function () {
    var p = posisi();
    pergi(butir[p.diAtas ? Math.min(p.i + 1, butir.length - 1) : p.i]);
  };
  var sebelum = function () {
    var p = posisi();
    var r = butir[p.i].getBoundingClientRect();
    // di tengah section panjang: k kembali ke awal section ini dulu
    pergi(butir[r.top < -SELISIH && !butir[p.i].contains(document.activeElement) ? p.i : Math.max(p.i - 1, 0)]);
  };
  var perluBerikut = function () {
    var perlu = butir.filter(function (s) { return s.hasAttribute("data-perlu"); });
    if (!perlu.length) return null;
    var p = posisi();
    var dari = p.diAtas ? p.i + 1 : p.i;
    for (var k = 0; k < butir.length; k++) {
      var s = butir[(dari + k) % butir.length];
      if (s.hasAttribute("data-perlu")) return s;
    }
    return perlu[0];
  };

  document.addEventListener("click", function (e) {
    var a = e.target.closest && e.target.closest("a.lompat-perlu");
    if (!a || e.ctrlKey || e.metaKey || e.shiftKey || e.button) return;
    var tujuan = perluBerikut();
    if (!tujuan) return;
    e.preventDefault();
    pergi(tujuan);
  });

  document.addEventListener("keydown", function (e) {
    if (abaikanPintasan(e)) return;
    if (e.key === "j") { e.preventDefault(); berikut(); }
    else if (e.key === "k") { e.preventDefault(); sebelum(); }
    else if (e.key === "n") {
      var lanjut = bilah && bilah.querySelector("a[data-laporan-berikut]");
      if (lanjut) { e.preventDefault(); location.href = lanjut.href; }
    }
  });

  // Setelah simpan, server mengalihkan ke #b-<butir>: fokuskan section itu agar j/k berlanjut dari sana.
  var awal = location.hash && document.getElementById(location.hash.slice(1));
  if (awal && butir.indexOf(awal) !== -1) awal.focus({ preventScroll: true });
})();

// Menilai.kirim(url, {body | json, accept}): satu-satunya jalan POST dari JS. Selalu memasang header
// X-Menilai: 1, karena server menolak POST pemicu job tanpa header itu (form lintas situs tidak bisa
// memasangnya). Dipakai form data-kirim-js di bawah dan konsol.js.
window.Menilai = window.Menilai || {};
window.Menilai.kirim = function (url, opsi) {
  opsi = opsi || {};
  var kepala = { "X-Menilai": "1", Accept: opsi.accept || "application/json" };
  var isi = opsi.body;
  if (opsi.json !== undefined) { isi = JSON.stringify(opsi.json); kepala["Content-Type"] = "application/json"; }
  return fetch(url, { method: "POST", body: isi, credentials: "same-origin", headers: kepala });
};

// Form aksi job (data-kirim-js): dikirim lewat Menilai.kirim (header X-Menilai: 1).
// Sukses -> pindah ke halaman tujuan redirect; galat HTML (form 400) atau sukses HTML tanpa redirect
// (hasil impor kalibrasi) -> halaman diganti;
// galat JSON (409 dan lainnya) -> pesan di [data-galat-aksi] form itu.
(function () {
  if (!window.fetch || !window.FormData) return;
  var tampilGalat = function (form, pesan) {
    var el = form.querySelector("[data-galat-aksi]");
    if (!el) { window.alert(pesan); return; }
    el.textContent = pesan;
    el.hidden = false;
  };
  document.addEventListener("submit", function (e) {
    var form = e.target;
    if (!form || !form.matches || !form.matches("form[data-kirim-js]")) return;
    e.preventDefault();
    if (form.dataset.mengirim) return; // klik ganda: satu permintaan saja
    form.dataset.mengirim = "1";
    var tombol = Array.prototype.slice.call(form.querySelectorAll('button[type="submit"]'));
    tombol.forEach(function (b) { b.disabled = true; });
    var galat = form.querySelector("[data-galat-aksi]");
    if (galat) galat.hidden = true;
    var lepas = function () {
      delete form.dataset.mengirim;
      tombol.forEach(function (b) { b.disabled = false; });
    };
    window.Menilai.kirim(form.action, { body: new FormData(form), accept: "text/html, application/json" })
    .then(function (res) {
      var jenis = res.headers.get("content-type") || "";
      var html = jenis.indexOf("text/html") === 0;
      if (res.ok && (res.redirected || !html)) { location.assign(res.url); return; }
      if (html) {
        return res.text().then(function (html) { document.open(); document.write(html); document.close(); });
      }
      return res.json().catch(function () { return {}; }).then(function (d) {
        tampilGalat(form, (d && typeof d.detail === "string") ? d.detail : "Gagal (" + res.status + ").");
        lepas();
      });
    }).catch(function () {
      tampilGalat(form, "Server tidak bisa dihubungi.");
      lepas();
    });
  });
})();

// Tab sumber laporan pada form batch: "Unggah" / "Folder di komputer ini".
// Panel yang tidak aktif dinonaktifkan (fieldset disabled) agar isiannya tidak ikut terkirim.
(function () {
  var daftar = document.querySelector("[data-tab-sumber]");
  if (!daftar) return;
  var tab = Array.prototype.slice.call(daftar.querySelectorAll("[data-tab]"));
  var pilih = function (nama, fokus) {
    tab.forEach(function (t) {
      var aktif = t.dataset.tab === nama;
      t.setAttribute("aria-selected", aktif ? "true" : "false");
      t.tabIndex = aktif ? 0 : -1;
      var panel = document.getElementById(t.getAttribute("aria-controls"));
      if (panel) { panel.hidden = !aktif; panel.disabled = !aktif; }
      if (aktif && fokus) t.focus();
    });
  };
  tab.forEach(function (t, i) {
    t.addEventListener("click", function () { pilih(t.dataset.tab, false); });
    t.addEventListener("keydown", function (e) {
      if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
      e.preventDefault();
      var j = (i + (e.key === "ArrowRight" ? 1 : tab.length - 1)) % tab.length;
      pilih(tab[j].dataset.tab, true);
    });
  });
  daftar.hidden = false;
  var awal = tab.filter(function (t) { return t.getAttribute("aria-selected") === "true"; })[0] || tab[0];
  pilih(awal.dataset.tab, false);
})();

// Halaman Sistem: periksa ulang daftar model (POST bertajuk X-Menilai lewat Menilai.kirim).
(function () {
  var tombol = document.querySelector("[data-segarkan]");
  if (!tombol) return;
  var info = document.querySelector("[data-segarkan-status]");
  tombol.hidden = false;
  tombol.addEventListener("click", function () {
    tombol.disabled = true;
    if (info) info.textContent = "Memeriksa ulang...";
    window.Menilai.kirim("/sistem/segarkan").then(function (r) {
      if (!r.ok) throw new Error("gagal");
      location.reload();
    }).catch(function () {
      tombol.disabled = false;
      if (info) info.textContent = "Gagal memeriksa ulang. Coba lagi.";
    });
  });
})();

// Antrean tinjau (/tinjau/{batch}): Enter = terima, angka + Enter di kolom skor = override, s = lewati,
// q = keluar ke tabel batch. Tidak aktif di kolom isian/tombol/tautan, kecuali Enter di kolom skor.
(function () {
  var form = document.querySelector("[data-antrean-form]");
  if (!form) return;
  var kolom = form.querySelector("[data-skor-tinjau]");
  var kirim = function (aksi) {
    var tombol = form.querySelector('button[data-aksi="' + aksi + '"]');
    if (!tombol || form.hasAttribute("data-terkirim")) return;
    form.setAttribute("data-terkirim", "");  // cegah kiriman ganda dari Enter yang ditahan
    if (form.requestSubmit) form.requestSubmit(tombol);
    else { tombol.click(); }
  };
  window.addEventListener("pageshow", function () { form.removeAttribute("data-terkirim"); });  // kembali lewat riwayat
  form.addEventListener("keydown", function (e) {
    if (e.target !== kolom || e.key !== "Enter" || e.isComposing) return;
    e.preventDefault();
    kirim(kolom.value.trim() ? "override" : "terima");
  });
  document.addEventListener("keydown", function (e) {
    if (e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey || e.repeat) return;
    var t = e.target;
    if (t && t.tagName && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT|BUTTON|A|SUMMARY)$/.test(t.tagName))) return;
    // widget fokus lain (penampil PDF, pembagi, apa pun ber-tabindex) memakai tombolnya sendiri
    if (t && t.closest && t.closest('#penampil-pdf, [role="separator"], [tabindex]:not([tabindex="-1"])')) return;
    if (e.key === "Enter") { e.preventDefault(); kirim("terima"); }
    else if (e.key === "s") { e.preventDefault(); kirim("lewati"); }
    else if (e.key === "q") {
      var keluar = document.querySelector("a[data-keluar]");
      if (keluar) { e.preventDefault(); location.href = keluar.href; }
    }
  });
})();

// Setujui massal (tabel batch): Hitung -> pratinjau "N butir akan disetujui" -> Setujui. Server memeriksa
// ulang saat Setujui; hasilnya dimuat ulang agar tabel menampilkan keadaan terbaru.
(function () {
  var wadah = document.querySelector("[data-massal]");
  if (!wadah || !window.Menilai || !window.fetch) return;
  var ambang = wadah.querySelector("[data-ambang]"), hasil = wadah.querySelector("[data-massal-hasil]");
  var hitung = wadah.querySelector("[data-hitung]"), setuju = wadah.querySelector("[data-setujui]");
  var galat = wadah.querySelector("[data-galat-aksi]");
  var dihitung = null;  // jumlah hasil pratinjau; dikirim sebagai "harap" agar server menolak bila sudah berubah
  var kirim = function (pratinjau) {
    var f = new FormData();
    f.append("ambang", ambang.value);
    if (pratinjau) f.append("pratinjau", "1");
    else if (dihitung !== null) f.append("harap", String(dihitung));
    return window.Menilai.kirim(wadah.getAttribute("data-url"), { body: f }).then(function (res) {
      return res.json().catch(function () { return {}; }).then(function (d) {
        if (!res.ok) throw new Error(typeof d.detail === "string" ? d.detail : "Gagal (" + res.status + ").");
        return d;
      });
    });
  };
  var tampilGalat = function (e) { galat.textContent = e.message || "Server tidak bisa dihubungi."; galat.hidden = false; };
  var reset = function () { dihitung = null; setuju.hidden = true; hasil.textContent = ""; galat.hidden = true; };
  ambang.addEventListener("input", reset);
  hitung.addEventListener("click", function () {
    reset();
    hitung.disabled = true;
    kirim(true).then(function (d) {
      dihitung = d.jumlah;
      hasil.textContent = d.jumlah + " butir akan disetujui";
      setuju.hidden = d.jumlah === 0;
      setuju.textContent = "Setujui " + d.jumlah + " butir";
    }).catch(tampilGalat).then(function () { hitung.disabled = false; });
  });
  setuju.addEventListener("click", function () {
    setuju.disabled = true;
    kirim(false).then(function () { location.reload(); }).catch(function (e) { tampilGalat(e); setuju.disabled = false; });
  });
})();

// Riwayat butir (halaman laporan): dimuat saat panel dibuka; Urungkan membatalkan perubahan terakhir.
(function () {
  var panel = document.querySelectorAll("details[data-riwayat]");
  if (!panel.length || !window.fetch) return;
  var angka = function (v) { return v === null || v === undefined ? "otomatis" : Number(v).toFixed(2); };
  var aksi = function (e) {
    if (e.catatan === "setujui-massal") return "Disetujui massal";
    if (e.catatan === "urungkan") return "Diurungkan";
    if (e.catatan === "auto score changed; approval cleared") return "Persetujuan dicabut (skor otomatis berubah)";
    if (e.catatan) return e.catatan;
    if (e.skor_baru === null && e.skor_lama !== null) return "Dikembalikan ke otomatis";
    return e.disetujui ? "Disetujui" : "Diubah";
  };
  var muat = function (p) {
    var daftar = p.querySelector("[data-riwayat-daftar]"), st = p.querySelector("[data-riwayat-status]");
    st.textContent = "Memuat...";
    return fetch(p.getAttribute("data-riwayat"), { headers: { Accept: "application/json" }, credentials: "same-origin" })
      .then(function (r) { if (!r.ok) throw new Error(); return r.json(); })
      .then(function (isi) {
        daftar.textContent = "";
        isi.forEach(function (e) {
          var li = document.createElement("li");
          li.textContent = e.waktu.replace("T", " ").replace("+00:00", " UTC") + " - " + aksi(e) + ": " + (e.skor_lama === e.skor_baru ? "skor tidak berubah" :
            "skor " + angka(e.skor_lama) + " \u2192 " + angka(e.skor_baru)) + (e.disetujui ? " (\u2713 disetujui)" : "");
          daftar.appendChild(li);
        });
        st.textContent = isi.length ? "" : "Belum ada perubahan.";
      }).catch(function () { st.textContent = "Riwayat tidak bisa dimuat."; });
  };
  Array.prototype.forEach.call(panel, function (p) {
    p.addEventListener("toggle", function () { if (p.open && !p.dataset.dimuat) { p.dataset.dimuat = "1"; muat(p); } });
    var tombol = p.querySelector("[data-urungkan]");
    if (!tombol || !window.Menilai) return;
    tombol.addEventListener("click", function () {
      var galat = p.querySelector("[data-galat-aksi]");
      tombol.disabled = true;
      galat.hidden = true;
      window.Menilai.kirim(tombol.getAttribute("data-urungkan")).then(function (r) {
        return r.json().catch(function () { return {}; }).then(function (d) {
          if (!r.ok) throw new Error(typeof d.detail === "string" ? d.detail : "Gagal (" + r.status + ").");
          if (!d.urungkan) { galat.textContent = "Tidak ada perubahan yang bisa diurungkan."; galat.hidden = false; tombol.disabled = false; return muat(p); }
          location.reload();
        });
      }).catch(function (e) { galat.textContent = e.message || "Server tidak bisa dihubungi."; galat.hidden = false; tombol.disabled = false; });
    });
  });
  // ---- bantuan: hash yang menunjuk ke dalam <details> membuka panelnya, lalu memfokuskan istilah ----
  var bukaBantuan = function (hash) {
    var id;
    try { id = decodeURIComponent((typeof hash === "string" ? hash : location.hash).slice(1)); } catch (e) { return; } // hash rusak, mis. #%E0
    var el = id && document.getElementById(id);
    var d = el && el.closest("details");
    if (!d) return;
    d.open = true;
    if (el !== d) el.focus();
  };
  window.addEventListener("hashchange", function () { bukaBantuan(); });
  // hash yang sama tidak memicu hashchange: klik kedua pada "i" tetap harus membuka panel yang sudah ditutup
  document.addEventListener("click", function (e) {
    var a = e.target.closest && e.target.closest('a[href^="#"]');
    if (a) bukaBantuan(a.getAttribute("href"));
  });
  bukaBantuan();
})();
