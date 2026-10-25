// Konsol: layar xterm.js untuk log job (SSE) + laci di setiap halaman (tombol `) + form halaman /konsol.
// Satu layar per halaman: di /konsol layarnya [data-konsol-panel], di halaman lain #laci-konsol.
// Baris log datang dari server sebagai string ANSI yang sudah dibersihkan; ditulis ke xterm, tidak
// pernah ke DOM sebagai HTML. Teks lain (nama job, pesan galat) lewat textContent.
// API: window.Konsol.buka(jobId) membuka layar dan mengalirkan log job itu.
(function () {
  "use strict";
  var laci = document.getElementById("laci-konsol");
  var halaman = document.querySelector("[data-konsol-halaman]");
  var root = halaman ? halaman.querySelector("[data-konsol-panel]") : laci;
  if (!root) return;

  var cari = function (sel) { return root.querySelector(sel); };
  var layar = cari("[data-konsol-layar]");
  var lencana = cari("[data-konsol-status]");
  var tombolBatal = cari("[data-konsol-batal]");
  var pesan = cari("[data-konsol-pesan]");
  var pilihJob = cari("[data-konsol-job]");
  var judul = cari("[data-konsol-judul]");
  var tombolBuka = document.querySelector("[data-buka-konsol]");
  var daftarJob = document.querySelector("[data-daftar-job]");
  var kosongJob = document.querySelector("[data-kosong-job]");

  var LABEL = { berjalan: "berjalan", selesai: "selesai", gagal: "gagal", dibatalkan: "dibatalkan", terputus: "terputus" };
  var term = null, fit = null, es = null, jobAktif = null, siap = null, fokusSebelum = null;
  var jobs = [];

  // ---------- pemuatan xterm (malas di luar halaman /konsol) ----------
  var muat = function (tag, atribut) {
    return new Promise(function (ok, gagal) {
      var el = document.createElement(tag);
      Object.keys(atribut).forEach(function (k) { el.setAttribute(k, atribut[k]); });
      el.onload = function () { ok(); };
      el.onerror = function () { gagal(new Error(atribut.src || atribut.href)); };
      document.head.appendChild(el);
    });
  };
  var siapkanXterm = function () {
    if (siap) return siap;
    var adaXterm = function () { return window.Terminal && window.FitAddon; };
    var urutan = Promise.resolve();
    if (!adaXterm() && laci && laci.dataset.xtermJs) {
      muat("link", { rel: "stylesheet", href: laci.dataset.xtermCss }).catch(function () {});
      urutan = muat("script", { src: laci.dataset.xtermJs })
        .then(function () { return muat("script", { src: laci.dataset.xtermFit }); });
    }
    // ukuran sel dihitung saat open(): tunggu JetBrains Mono agar lebar kolom benar
    var huruf = document.fonts && document.fonts.load ? document.fonts.load('13px "JetBrains Mono"').catch(function () {}) : null;
    siap = Promise.all([urutan, huruf]).then(function () {
      if (!adaXterm()) throw new Error("xterm tidak termuat");
      buatTerminal();
    });
    siap.catch(function () {
      siap = null;
      tampilPesan("Layar konsol gagal dimuat. Muat ulang halaman; bila tetap gagal, pasang ulang MENILAI (berkas static/vendor/xterm hilang).");
    });
    return siap;
  };

  var token = function (nama, cadangan) {
    var v = getComputedStyle(document.documentElement).getPropertyValue("--" + nama).trim();
    return v || cadangan;
  };
  var buatTerminal = function () {
    var latar = token("konsol-latar", "#0B1315"), teks = token("konsol-teks", "#DCE5E3");
    term = new window.Terminal({
      scrollback: 5000, convertEol: true, disableStdin: true,
      fontFamily: '"JetBrains Mono", ui-monospace, "SF Mono", Menlo, Consolas, monospace',
      fontSize: 13, lineHeight: 1.25, cursorBlink: false, cursorInactiveStyle: "none",
      theme: {
        background: latar, foreground: teks, cursor: latar, cursorAccent: latar,
        selectionBackground: token("konsol-pilih", "#2A3F6E"),
        black: latar, brightBlack: token("konsol-abu", "#9AAAA8"),
        red: token("konsol-merah", "#F08A80"), brightRed: token("konsol-merah", "#F08A80"),
        yellow: token("konsol-kuning", "#E2A54B"), brightYellow: token("konsol-kuning", "#E2A54B"),
        green: token("konsol-hijau", "#6FCF9B"), brightGreen: token("konsol-hijau", "#6FCF9B"),
        blue: token("konsol-biru", "#8FA9F0"), brightBlue: token("konsol-biru", "#8FA9F0"),
        white: teks, brightWhite: teks
      }
    });
    fit = new window.FitAddon.FitAddon();
    term.loadAddon(fit);
    layar.textContent = "";
    term.open(layar);
    sesuaikan();
    if (window.ResizeObserver) new ResizeObserver(sesuaikan).observe(layar);
    else window.addEventListener("resize", sesuaikan);
  };
  var bingkai = 0;
  var sesuaikan = function () {
    if (bingkai) return;
    bingkai = requestAnimationFrame(function () {
      bingkai = 0;
      if (!fit || !layar.offsetWidth || !layar.offsetHeight) return; // laci tertutup: tidak diukur
      try { fit.fit(); } catch (e) { /* elemen belum terukur */ }
    });
  };

  // ---------- status, pesan ----------
  var setStatus = function (status) {
    if (lencana) {
      lencana.setAttribute("data-status", status || "menunggu");
      lencana.textContent = status ? (LABEL[status] || status) : "belum dipilih";
    }
    if (tombolBatal) { tombolBatal.hidden = status !== "berjalan"; tombolBatal.disabled = false; }
  };
  var tampilPesan = function (teks) {
    if (!pesan) return;
    pesan.textContent = teks || "";
    pesan.hidden = !teks;
  };
  var namaJob = function (j) { return "#" + j.id + " " + j.jenis; };
  // "2026-10-25T17:44:40+00:00" -> waktu lokal "25/10/2026 00.44" (sama dengan teks server)
  var waktuLokal = function (iso) {
    var d = iso ? new Date(iso) : null;
    if (!d || isNaN(d)) return iso || "";
    var dua = function (n) { return (n < 10 ? "0" : "") + n; };
    return dua(d.getDate()) + "/" + dua(d.getMonth() + 1) + "/" + d.getFullYear() + " " + dua(d.getHours()) + "." + dua(d.getMinutes());
  };

  // ---------- daftar job (pilihan di laci, riwayat di halaman) ----------
  var gambarDaftar = function () {
    if (pilihJob) {
      pilihJob.textContent = "";
      if (!jobs.length) pilihJob.appendChild(new Option("Belum ada proses", ""));
      jobs.forEach(function (j) {
        pilihJob.appendChild(new Option(namaJob(j) + " · " + (LABEL[j.status] || j.status), String(j.id)));
      });
      if (jobAktif != null) pilihJob.value = String(jobAktif);
    }
    if (daftarJob) {
      daftarJob.textContent = "";
      jobs.forEach(function (j) {
        var li = document.createElement("li");
        li.setAttribute("data-job-id", String(j.id));
        var b = document.createElement("button");
        b.type = "button"; b.className = "baris-job";
        b.setAttribute("data-buka-job", String(j.id));
        if (String(j.id) === String(jobAktif)) b.setAttribute("aria-current", "true");
        var nama = document.createElement("span"); nama.className = "job-nama"; nama.textContent = namaJob(j);
        var st = document.createElement("span"); st.className = "lencana";
        st.setAttribute("data-status", j.status); st.textContent = LABEL[j.status] || j.status;
        var arg = document.createElement("span"); arg.className = "job-argumen";
        arg.textContent = Object.keys(j.argumen || {}).map(function (k) { return k + "=" + j.argumen[k]; }).join(" ");
        var waktu = document.createElement("span"); waktu.className = "job-waktu"; waktu.textContent = waktuLokal(j.dibuat);
        b.appendChild(nama); b.appendChild(st); b.appendChild(arg); b.appendChild(waktu);
        li.appendChild(b);
        daftarJob.appendChild(li);
      });
    }
    if (kosongJob) kosongJob.hidden = jobs.length > 0;
  };
  var segarkanDaftar = function () {
    return fetch("/api/konsol/job", { headers: { Accept: "application/json" }, credentials: "same-origin" })
      .then(function (res) { if (!res.ok) throw new Error(res.status); return res.json(); })
      .then(function (d) { jobs = Array.isArray(d) ? d : []; gambarDaftar(); return jobs; })
      .catch(function () { return jobs; }); // daftar gagal dimuat: tetap pakai yang lama
  };
  var cariJob = function (id) {
    return jobs.filter(function (j) { return String(j.id) === String(id); })[0];
  };

  // ---------- stream SSE ----------
  var hentiStream = function () { if (es) { es.close(); es = null; } };
  var alirkan = function (id) {
    hentiStream();
    tampilPesan("");
    jobAktif = id;
    var j = cariJob(id);
    if (judul) judul.textContent = j ? "Log " + namaJob(j) : "Log #" + id;
    setStatus(j ? j.status : null);
    gambarDaftar();
    term.reset();
    var sumber = new EventSource("/api/konsol/job/" + encodeURIComponent(id) + "/stream");
    es = sumber;
    sumber.onmessage = function (e) {
      var baris;
      try { baris = JSON.parse(e.data); } catch (x) { return; }
      if (typeof baris === "string") term.writeln(baris);
    };
    sumber.addEventListener("selesai", function (e) {
      if (es !== sumber) return;
      var d = {};
      try { d = JSON.parse(e.data) || {}; } catch (x) { /* abaikan */ }
      hentiStream();
      setStatus(d.status || "selesai");
      segarkanDaftar();
    });
    sumber.onerror = function () {
      if (es !== sumber) return;
      hentiStream(); // jangan biarkan EventSource menyambung ulang tanpa henti
      tampilPesan("Aliran log terputus. Pilih proses ini lagi untuk mencoba ulang; bila tetap gagal, pastikan `menilai web` masih berjalan.");
      segarkanDaftar().then(function () { var k = cariJob(id); setStatus(k ? k.status : null); });
    };
  };

  // ---------- laci ----------
  var laciTerbuka = function () { return laci && !laci.hidden; };
  var bukaLaci = function () {
    if (!laci || !laci.hidden) return;
    fokusSebelum = document.activeElement;
    laci.hidden = false;
    document.documentElement.classList.add("laci-terbuka");
    if (tombolBuka) tombolBuka.setAttribute("aria-expanded", "true");
    laci.focus({ preventScroll: true });
    sesuaikan();
  };
  var tutupLaci = function () {
    if (!laciTerbuka()) return;
    hentiStream(); // laci tertutup tidak perlu menyedot log; dibuka lagi = diputar ulang dari awal
    laci.hidden = true;
    document.documentElement.classList.remove("laci-terbuka");
    if (tombolBuka) tombolBuka.setAttribute("aria-expanded", "false");
    var kembali = fokusSebelum && fokusSebelum !== document.body && document.contains(fokusSebelum) ? fokusSebelum : tombolBuka;
    if (kembali && kembali.focus) kembali.focus({ preventScroll: true });
  };

  // buka(jobId): tampilkan layar dan alirkan job itu; tanpa jobId: job terakhir yang dilihat atau yang terbaru.
  var buka = function (jobId) {
    if (!halaman) bukaLaci();
    return Promise.all([siapkanXterm(), segarkanDaftar()]).then(function () {
      var id = jobId != null ? jobId : (jobAktif != null ? jobAktif : (jobs[0] && jobs[0].id));
      if (id == null) {
        setStatus(null);
        term.reset();
        term.writeln("\x1b[90mBelum ada proses. Jalankan perintah " + (halaman ? "di atas" : "dari halaman Konsol") + ".\x1b[0m");
        return;
      }
      alirkan(id);
    }).catch(function () { /* pesan sudah ditampilkan oleh siapkanXterm */ });
  };
  window.Konsol = { buka: buka, tutup: tutupLaci };

  // ---------- pintasan ` (tidak saat mengetik) ----------
  function abaikanPintasan(e) {
    if (e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey) return true;
    var t = e.target;
    if (!t || !t.tagName) return false;
    if (t.closest && t.closest(".xterm")) return false; // textarea bantu xterm; stdin mati
    return t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName);
  }
  document.addEventListener("keydown", function (e) {
    if (!laci) return;
    if (e.key === "Escape" && laciTerbuka() && laci.contains(e.target)) { e.preventDefault(); tutupLaci(); return; }
    if (e.key !== "`" || abaikanPintasan(e)) return;
    e.preventDefault();
    if (laciTerbuka()) tutupLaci(); else buka();
  }, true); // fase capture: xterm menelan Escape/` di textarea bantunya sebelum sampai ke document
  if (tombolBuka) {
    tombolBuka.addEventListener("click", function (e) {
      if (e.ctrlKey || e.metaKey || e.shiftKey || e.button) return; // tab baru: biarkan ke /konsol
      e.preventDefault();
      if (laciTerbuka()) tutupLaci(); else buka();
    });
  }
  var tombolTutup = cari("[data-konsol-tutup]");
  if (tombolTutup) tombolTutup.addEventListener("click", tutupLaci);
  if (pilihJob) pilihJob.addEventListener("change", function () { if (pilihJob.value) buka(pilihJob.value); });

  // ---------- Batalkan ----------
  var pesanGalat = function (res, d) {
    var detail = d && typeof d.detail === "string" ? d.detail : "";
    if (res.status === 409) return (detail || "Proses ini sudah tidak berjalan") + ". Muat ulang daftar untuk melihat statusnya.";
    if (res.status === 422) return (detail || "Argumen tidak valid") + ". Perbaiki isian lalu jalankan lagi.";
    if (res.status >= 500) return "Server galat (" + res.status + "). Lihat terminal tempat `menilai web` berjalan.";
    return detail || "Ditolak server (" + res.status + ").";
  };
  var JARINGAN = "Server tidak bisa dihubungi. Pastikan `menilai web` masih berjalan, lalu muat ulang halaman.";
  if (tombolBatal) {
    tombolBatal.addEventListener("click", function () {
      if (jobAktif == null) return;
      tombolBatal.disabled = true;
      window.Menilai.kirim("/api/konsol/job/" + encodeURIComponent(jobAktif) + "/batal").then(function (res) {
        if (res.ok) { if (lencana) lencana.textContent = "membatalkan…"; return; }
        return res.json().catch(function () { return {}; }).then(function (d) {
          tampilPesan(pesanGalat(res, d));
          tombolBatal.disabled = false;
        });
      }).catch(function () { tampilPesan(JARINGAN); tombolBatal.disabled = false; });
    });
  }

  // ---------- halaman /konsol: riwayat + form ----------
  if (!halaman) return;
  document.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest("[data-buka-job]");
    if (b) buka(b.getAttribute("data-buka-job"));
  });
  var form = halaman.querySelector("[data-form-konsol]");
  if (form) {
    var pilih = form.querySelector("[data-pilih-perintah]");
    var galat = form.querySelector("[data-galat-konsol]");
    var setGalat = function (teks) { if (galat) { galat.textContent = teks || ""; galat.hidden = !teks; } };
    var kelompok = Array.prototype.slice.call(form.querySelectorAll("[data-argumen-untuk]"));
    var aktifkan = function () {
      kelompok.forEach(function (fs) {
        var ya = fs.getAttribute("data-argumen-untuk") === pilih.value;
        fs.hidden = !ya; fs.disabled = !ya;
      });
      setGalat("");
    };
    pilih.addEventListener("change", aktifkan);
    aktifkan();
    form.addEventListener("submit", function (e) {
      e.preventDefault();
      if (form.dataset.mengirim) return;
      var fs = kelompok.filter(function (f) { return !f.disabled; })[0];
      var argumen = {};
      Array.prototype.forEach.call(fs ? fs.querySelectorAll("[data-arg]") : [], function (el) {
        var k = el.getAttribute("data-arg");
        if (el.type === "checkbox") { argumen[k] = el.checked; return; }
        var v = el.value.trim();
        if (v === "") return; // kosong = pakai bawaan server
        argumen[k] = el.getAttribute("data-jenis") === "angka" ? Number(v) : v;
      });
      var tombol = form.querySelector("[data-konsol-perintah]");
      form.dataset.mengirim = "1";
      if (tombol) tombol.disabled = true;
      setGalat("");
      var lepas = function () { delete form.dataset.mengirim; if (tombol) tombol.disabled = false; };
      window.Menilai.kirim("/api/konsol/jalankan", { json: { perintah: pilih.value, argumen: argumen } })
        .then(function (res) {
          return res.json().catch(function () { return {}; }).then(function (d) {
            lepas();
            if (res.ok && d && d.job_id != null) return buka(d.job_id);
            setGalat(pesanGalat(res, d));
          });
        })
        .catch(function () { lepas(); setGalat(JARINGAN); });
    });
  }
  // Riwayat sudah dirender server; buka job terbaru agar layar tidak kosong.
  buka();
})();
