// Editor rubrik (/rubrik/{modul}/ubah) dan form "Modul baru" di /rubrik.
// Formulir dibangun dari JSON awal (#data-rubrik) dengan createElement; semua teks lewat value/textContent.
// Setiap perubahan memicu validasi server (debounce 300 ms) yang mengisi total, jumlah per bagian, dan
// daftar galat; Simpan nonaktif selama ada galat. POST lewat Menilai.kirim (header X-Menilai: 1).
(function () {
  "use strict";

  // ---- form "Modul baru" di halaman daftar rubrik ----
  var formBaru = document.querySelector("[data-form-modul-baru]");
  if (formBaru && window.Menilai && window.Menilai.kirim) {
    formBaru.addEventListener("submit", function (e) {
      e.preventDefault();
      var galat = formBaru.querySelector("[data-galat-aksi]");
      var tombol = formBaru.querySelector('button[type="submit"]');
      galat.hidden = true;
      tombol.disabled = true;
      window.Menilai.kirim(formBaru.action, {
        json: { modul: formBaru.elements.modul.value.trim(), dari: formBaru.elements.dari.value }
      }).then(function (res) {
        return res.json().catch(function () { return {}; }).then(function (d) {
          if (res.ok && d.url) { location.assign(d.url); return; }
          galat.textContent = typeof d.detail === "string" ? d.detail : "Gagal membuat modul (" + res.status + ").";
          galat.hidden = false;
          tombol.disabled = false;
        });
      }).catch(function () {
        galat.textContent = "Server tidak bisa dihubungi.";
        galat.hidden = false;
        tombol.disabled = false;
      });
    });
  }

  var form = document.querySelector("[data-editor-rubrik]");
  var sumberData = document.getElementById("data-rubrik");
  if (!form || !sumberData) return;

  var awal = JSON.parse(sumberData.textContent);
  var daftarBagian = form.querySelector("[data-daftar-bagian]");
  var yaml = form.querySelector("[data-yaml]");
  var tombolSimpan = form.querySelector("[data-simpan]");
  var pesanSimpan = form.querySelector("[data-pesan-simpan]");
  var elTotal = form.querySelector("[data-total]");
  var elPerBagian = form.querySelector("[data-per-bagian]");
  var wadahGalat = form.querySelector("[data-galat-wadah]");
  var elGalat = form.querySelector("[data-galat]");
  var lencana = document.querySelector("[data-lencana-sumber]");
  var wadahPeringatan = form.querySelector("[data-peringatan-wadah]");
  var elPeringatan = form.querySelector("[data-peringatan]");
  var elTersimpan = form.querySelector("[data-tersimpan]");
  var inputVersi = form.querySelector("[data-versi-input]");
  // Versi rubrik yang menjadi dasar editor ini; server menolak (409) simpan bila rubrik sudah berubah.
  var versiDasar = form.getAttribute("data-versi-dasar");
  var bentrok = null;  // pesan 409 terakhir; selama terisi, Simpan nonaktif dan pesannya tetap di atas daftar
  function daftar(x) { return Array.isArray(x) ? x : []; }  // YAML rusak (mis. bagian: xx) tidak mematahkan formulir
  var idAwal = {};  // id butir yang sudah ada di berkas: tidak bisa diubah, hapus perlu konfirmasi
  function catatIdAwal(data) {
    idAwal = {};
    daftar(data.bagian).forEach(function (bag) {
      daftar(bag && bag.butir).forEach(function (b) { if (b) idAwal[b.id] = true; });
    });
  }
  catatIdAwal(awal);
  var nomor = 0;  // id unik untuk pasangan label/isian

  // ---- pembangun elemen ----
  function el(tag, atribut, anak) {
    var e = document.createElement(tag);
    Object.keys(atribut || {}).forEach(function (k) {
      if (k === "teks") e.textContent = atribut[k];
      else if (k === "kelas") e.className = atribut[k];
      else e.setAttribute(k, atribut[k]);
    });
    (anak || []).forEach(function (a) { if (a) e.appendChild(a); });
    return e;
  }
  function teks(v) { return v === null || v === undefined ? "" : String(v); }

  // Isian berlabel. jenis: "input" | "textarea" | "select"; kunci dipasang sebagai atribut data-<lingkup>.
  function isian(lingkup, kunci, label, nilai, opsi) {
    opsi = opsi || {};
    var id = "f" + (++nomor);
    var kendali;
    if (opsi.pilihan) {
      kendali = el("select", { id: id });
      opsi.pilihan.forEach(function (p) {
        var o = el("option", { value: p, teks: p });
        if (p === nilai) o.selected = true;
        kendali.appendChild(o);
      });
    } else if (opsi.baris) {
      kendali = el("textarea", { id: id, rows: String(opsi.baris) });
      kendali.value = teks(nilai);
    } else {
      kendali = el("input", { id: id, autocomplete: "off" });
      if (opsi.angka) kendali.setAttribute("inputmode", "decimal");
      kendali.value = teks(nilai);
    }
    kendali.setAttribute("data-" + lingkup, kunci);
    if (opsi.hanyaBaca) { kendali.readOnly = true; kendali.setAttribute("aria-describedby", "cat-id-tetap"); }
    return el("label", { kelas: "isian " + (opsi.kelas || ""), "for": id }, [el("span", { teks: label }), kendali]);
  }

  function tombolHapus(label, aksi) {
    var b = el("button", { type: "button", kelas: "hapus-baris", teks: "Hapus", "aria-label": label });
    b.addEventListener("click", aksi);
    return b;
  }

  function barisKriteria(k) {
    var tr = el("tr", { "data-kriteria": "" });
    var sel = function (kunci, nilai, label, angka) {
      var input = el("input", { "aria-label": label, autocomplete: "off" });
      if (angka) input.setAttribute("inputmode", "decimal");
      input.value = teks(nilai);
      input.setAttribute("data-kri", kunci);
      return el("td", angka ? { kelas: "angka" } : {}, [input]);
    };
    tr.appendChild(sel("id", k.id, "Id kriteria"));
    tr.appendChild(sel("deskripsi", k.deskripsi, "Deskripsi kriteria"));
    tr.appendChild(sel("bobot", k.bobot, "Bobot kriteria (0 sampai 1)", true));
    tr.appendChild(el("td", {}, [tombolHapus("Hapus kriteria " + teks(k.id), function () {
      tr.remove(); berubah();
    })]));
    return tr;
  }

  function blokButir(b, baru) {
    var kunciAda = !baru && idAwal[b.id];
    var sec = el("section", { kelas: "butir-edit", "data-butir": "" });
    var judulBaris = el("div", { kelas: "baris-butir" }, [
      isian("but", "id", "Id", b.id, { hanyaBaca: kunciAda, kelas: "isian-id" }),
      isian("but", "judul", "Judul butir", b.judul, { kelas: "isian-judul" }),
      isian("but", "bobot", "Bobot", b.bobot, { angka: true, kelas: "isian-bobot" }),
      isian("but", "tipe", "Tipe", b.tipe || "praktik", { pilihan: ["praktik", "teori"] }),
      tombolHapus("Hapus butir " + teks(b.id), function () {
        var id = sec.querySelector('[data-but="id"]').value;
        if (kunciAda && !window.confirm("Hapus butir " + id + "? Skor butir ini di batch lama tetap tersimpan, " +
            "tetapi tidak tampil lagi di tabel dan ekspor setelah rubrik disimpan.")) return;
        sec.remove(); berubah();
      })
    ]);
    var tbody = el("tbody");
    daftar(b.kriteria).forEach(function (k) { if (k) tbody.appendChild(barisKriteria(k)); });
    var tambahK = el("button", { type: "button", teks: "+ Tambah kriteria" });
    tambahK.addEventListener("click", function () {
      var tr = barisKriteria({ id: "k" + (tbody.children.length + 1), deskripsi: "", bobot: "" });
      tbody.appendChild(tr);
      tr.querySelector("input").focus();
      berubah();
    });
    var jumlahK = el("span", { kelas: "kecil", "data-jumlah-kriteria": "" });
    var rinci = el("details", { kelas: "rinci-butir" }, [
      el("summary", { teks: "Soal, kunci, kata kunci, kriteria (" + daftar(b.kriteria).length + ")" }),
      el("div", { kelas: "isi-rinci" }, [
        isian("but", "soal", "Soal", b.soal, { baris: 3, kelas: "lebar" }),
        isian("but", "kunci_poin", "Kunci poin (satu per baris)", daftar(b.kunci_poin).join("\n"), { baris: 3 }),
        isian("but", "keyword", "Kata kunci (satu per baris)", daftar(b.keyword).join("\n"), { baris: 3 }),
        isian("but", "kode_referensi", "Kode referensi (boleh kosong)", b.kode_referensi, { baris: 3, kelas: "lebar kode" }),
        el("div", { kelas: "lebar" }, [
          el("table", { kelas: "polos tabel-kriteria" }, [
            el("caption", {}, [el("span", { teks: "Kriteria " }), jumlahK]),
            el("thead", {}, [el("tr", {}, [
              el("th", { teks: "Id" }), el("th", { teks: "Deskripsi" }),
              el("th", { kelas: "angka", teks: "Bobot" }), el("th", {}, [el("span", { kelas: "visually-hidden", teks: "Aksi" })])
            ])]),
            tbody
          ]),
          tambahK
        ])
      ])
    ]);
    if (baru) rinci.open = true;
    sec.appendChild(judulBaris);
    sec.appendChild(rinci);
    return sec;
  }

  function blokBagian(bag, baru) {
    var sec = el("section", { kelas: "bagian-edit", "data-bagian": "" });
    var kepala = el("div", { kelas: "kepala-bagian" }, [
      isian("bag", "id", "Id bagian", bag.id, { hanyaBaca: !baru, kelas: "isian-id" }),
      isian("bag", "judul", "Judul bagian", bag.judul, { kelas: "isian-judul" }),
      isian("bag", "bobot", "Bobot bagian", bag.bobot, { angka: true, kelas: "isian-bobot" }),
      tombolHapus("Hapus bagian " + teks(bag.id), function () {
        var n = sec.querySelectorAll("[data-butir]").length;
        if (n && !window.confirm("Hapus bagian ini beserta " + n + " butirnya?")) return;
        sec.remove(); berubah();
      })
    ]);
    var wadahButir = el("div", { kelas: "daftar-butir", "data-daftar-butir": "" });
    daftar(bag.butir).forEach(function (b) { if (b) wadahButir.appendChild(blokButir(b, false)); });
    var tambah = el("button", { type: "button", teks: "+ Tambah butir" });
    tambah.addEventListener("click", function () {
      var sec2 = blokButir({ id: "", judul: "", bobot: "", tipe: "praktik", soal: "",
        kriteria: [{ id: "k1", deskripsi: "", bobot: 1 }] }, true);
      wadahButir.appendChild(sec2);
      sec2.querySelector('[data-but="id"]').focus();
      berubah();
    });
    sec.appendChild(kepala);
    sec.appendChild(el("p", { kelas: "jumlah-bagian kecil", "data-jumlah-bagian": "" }));
    sec.appendChild(wadahButir);
    sec.appendChild(el("p", {}, [tambah]));
    return sec;
  }

  function bangun(data) {
    Array.prototype.forEach.call(form.querySelectorAll("[data-umum]"), function (k) {
      var v = data[k.getAttribute("data-umum")];
      k.value = teks(v);
    });
    daftarBagian.textContent = "";
    daftarBagian.appendChild(el("p", { id: "cat-id-tetap", kelas: "kecil redup",
      teks: "Id butir dan bagian yang sudah ada tidak bisa diubah, karena skor tersimpan memakai id itu." }));
    daftar(data.bagian).forEach(function (bag) { if (bag) daftarBagian.appendChild(blokBagian(bag, false)); });
    perbaruiLencana(data.sumber_bobot);
  }

  // ---- pengumpul data dari formulir ----
  function angka(s) {
    var t = String(s).trim().replace(",", ".");
    return /^-?\d+(\.\d+)?$/.test(t) ? Number(t) : t;
  }
  function baris(s) {
    return String(s).split("\n").map(function (x) { return x.trim(); }).filter(Boolean);
  }
  function nilai(lingkup, akar, kunci) {
    var k = akar.querySelector("[data-" + lingkup + '="' + kunci + '"]');
    return k ? k.value : "";
  }
  function kumpulkan() {
    var d = { modul: awal.modul };
    Array.prototype.forEach.call(form.querySelectorAll("[data-umum]"), function (k) {
      var kunci = k.getAttribute("data-umum");
      d[kunci] = /gerbang|ambang/.test(kunci) ? angka(k.value) : k.value;
    });
    d.bagian = Array.prototype.map.call(daftarBagian.querySelectorAll("[data-bagian]"), function (sb) {
      return {
        id: nilai("bag", sb, "id").trim(), judul: nilai("bag", sb, "judul"), bobot: angka(nilai("bag", sb, "bobot")),
        butir: Array.prototype.map.call(sb.querySelectorAll("[data-butir]"), function (st) {
          var kode = nilai("but", st, "kode_referensi");
          return {
            id: nilai("but", st, "id").trim(), judul: nilai("but", st, "judul"), bobot: angka(nilai("but", st, "bobot")),
            tipe: nilai("but", st, "tipe"), soal: nilai("but", st, "soal"),
            kriteria: Array.prototype.map.call(st.querySelectorAll("[data-kriteria]"), function (tr) {
              return { id: nilai("kri", tr, "id").trim(), deskripsi: nilai("kri", tr, "deskripsi"),
                       bobot: angka(nilai("kri", tr, "bobot")) };
            }),
            kunci_poin: baris(nilai("but", st, "kunci_poin")),
            keyword: baris(nilai("but", st, "keyword")),
            kode_referensi: kode.trim() ? kode : null
          };
        })
      };
    });
    return d;
  }

  // ---- jumlah lokal (seketika, tanpa menunggu server) ----
  function jumlahLokal() {
    Array.prototype.forEach.call(daftarBagian.querySelectorAll("[data-butir]"), function (st) {
      var s = 0, ok = true;
      Array.prototype.forEach.call(st.querySelectorAll('[data-kri="bobot"]'), function (i) {
        var v = angka(i.value);
        if (typeof v === "number") s += v; else ok = false;
      });
      var out = st.querySelector("[data-jumlah-kriteria]");
      var pas = ok && Math.abs(s - 1) < 1e-6;
      out.textContent = pas ? "(jumlah bobot 1 ✓)" : "(jumlah bobot " + bulat(s) + ", harus 1 ✕)";
      out.className = "kecil " + (pas ? "redup" : "st-gagal");
    });
    Array.prototype.forEach.call(daftarBagian.querySelectorAll("[data-bagian]"), function (sb) {
      var s = 0;
      Array.prototype.forEach.call(sb.querySelectorAll('[data-but="bobot"]'), function (i) {
        var v = angka(i.value); if (typeof v === "number") s += v;
      });
      var b = angka(nilai("bag", sb, "bobot"));
      var pas = typeof b === "number" && Math.abs(s - b) < 1e-6;
      var out = sb.querySelector("[data-jumlah-bagian]");
      out.textContent = pas ? "✓ Jumlah butir " + bulat(s) + " sama dengan bobot bagian"
        : "✕ Jumlah butir " + bulat(s) + ", bobot bagian " + (typeof b === "number" ? bulat(b) : "belum angka");
      out.className = "jumlah-bagian kecil " + (pas ? "redup" : "st-gagal");
    });
  }
  function bulat(x) { return String(Math.round(x * 1e6) / 1e6); }

  function perbaruiLencana(sumber) {
    if (!lencana) return;
    var rapat = sumber === "rapat";
    lencana.textContent = rapat ? "bobot rapat" : "belum disahkan rapat";
    lencana.className = "lencana " + (rapat ? "lc-ok" : "lc-perlu");
  }

  // ---- tab Formulir / YAML ----
  var tab = form.getAttribute("data-tab-awal") === "yaml" ? "yaml" : "formulir";
  var formBerubah = false, yamlBerubah = false;  // sejak sinkron terakhir antar tab
  var tombolTab = Array.prototype.slice.call(form.querySelectorAll("[data-tab-editor] [data-tab]"));
  function tampilTab(nama, fokus) {
    tab = nama;
    tombolTab.forEach(function (t) {
      var aktif = t.dataset.tab === nama;
      t.setAttribute("aria-selected", aktif ? "true" : "false");
      t.tabIndex = aktif ? 0 : -1;
      document.getElementById(t.getAttribute("aria-controls")).hidden = !aktif;
      if (aktif && fokus) t.focus();
    });
  }
  function pindahTab(nama, fokus) {
    if (nama === tab) return;
    if (nama === "yaml") {
      if (!formBerubah) { tampilTab("yaml", fokus); return; }
      periksa(kumpulkan()).then(function (d) {
        if (d && typeof d.yaml === "string") { yaml.value = d.yaml; formBerubah = false; yamlBerubah = false; }
        tampilTab("yaml", fokus);
      });
      return;
    }
    if (!yamlBerubah) { tampilTab("formulir", fokus); return; }
    periksa({ yaml: yaml.value }).then(function (d) {
      if (!d || !d.data || typeof d.data !== "object") {
        tampilkan(d || { ok: false, galat: ["YAML belum bisa dibaca; perbaiki dulu sebelum kembali ke Formulir."] });
        return;
      }
      bangun(d.data);
      yamlBerubah = false; formBerubah = false;
      jumlahLokal();
      tampilTab("formulir", fokus);
    });
  }
  tombolTab.forEach(function (t, i) {
    t.addEventListener("click", function () { pindahTab(t.dataset.tab, false); });
    t.addEventListener("keydown", function (e) {
      if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
      e.preventDefault();
      pindahTab(tombolTab[(i + 1) % tombolTab.length].dataset.tab, true);
    });
  });

  // ---- validasi langsung ----
  var urutan = 0, tunda = null, kotor = false;
  function muatan() { return tab === "yaml" ? { yaml: yaml.value } : kumpulkan(); }
  function periksa(isi) {
    var ke = ++urutan;
    return window.Menilai.kirim(form.getAttribute("data-validasi"), { json: isi })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (ke === urutan) tampilkan(d);  // jawaban lama yang datang terlambat diabaikan
        return d;
      })
      .catch(function () {
        if (ke === urutan) {
          tombolSimpan.disabled = true;
          pesanSimpan.textContent = "Server tidak bisa dihubungi; perubahan belum diperiksa.";
        }
        return null;
      });
  }
  function tampilkan(d) {
    var total = typeof d.total === "number" ? d.total : null;
    var totalPas = total !== null && Math.abs(total - 100) < 1e-6;
    elTotal.textContent = total === null ? "Total modul: belum bisa dihitung"
      : (totalPas ? "✓ " : "✕ ") + "Total modul: " + bulat(total) + " dari 100";
    elTotal.className = "total-modul " + (totalPas ? "" : "st-gagal");
    elPerBagian.textContent = "";
    (d.per_bagian || []).forEach(function (b) {
      var pas = b.bobot !== null && Math.abs(b.total - b.bobot) < 1e-6;
      elPerBagian.appendChild(el("li", { kelas: pas ? "" : "st-gagal",
        teks: (pas ? "✓ " : "✕ ") + b.id + ": butir " + bulat(b.total) + " / bagian " +
              (b.bobot === null ? "?" : bulat(b.bobot)) }));
    });
    elGalat.textContent = "";
    (d.galat || []).forEach(function (g) { elGalat.appendChild(el("li", { teks: g })); });
    wadahGalat.hidden = !(d.galat && d.galat.length);
    elPeringatan.textContent = "";
    daftar(d.peringatan).forEach(function (g) { elPeringatan.appendChild(el("li", { teks: g })); });
    wadahPeringatan.hidden = !daftar(d.peringatan).length;
    if (bentrok) {  // pesan bentrok tetap tampil; Simpan tetap nonaktif sampai halaman dimuat ulang
      if (!daftar(d.galat).length || d.galat[0] !== bentrok) elGalat.insertBefore(el("li", { teks: bentrok }), elGalat.firstChild);
      wadahGalat.hidden = false;
      tombolSimpan.disabled = true;
      pesanSimpan.textContent = "Tidak disimpan. Salin perubahan Anda (tab YAML), lalu muat ulang halaman.";
      return;
    }
    tombolSimpan.disabled = !d.ok;
    var n = (d.galat || []).length;
    pesanSimpan.textContent = d.ok ? (kotor ? "Siap disimpan." : "Belum ada perubahan.")
      : "Simpan nonaktif: " + n + " masalah harus diperbaiki dulu.";
    if (d.data && d.data.sumber_bobot) perbaruiLencana(d.data.sumber_bobot);
  }
  function berubah(e) {
    kotor = true;
    if (elTersimpan) elTersimpan.hidden = true;
    if (e && e.target === yaml) yamlBerubah = true; else formBerubah = true;
    if (e && e.target && e.target.getAttribute && e.target.getAttribute("data-umum") === "sumber_bobot") {
      perbaruiLencana(e.target.value);
    }
    if (tab === "formulir") jumlahLokal();
    if (!bentrok) pesanSimpan.textContent = "Memeriksa...";
    clearTimeout(tunda);
    tunda = setTimeout(function () { periksa(muatan()); }, 300);
  }
  form.addEventListener("input", berubah);
  form.addEventListener("change", function (e) { if (e.target.tagName === "SELECT") berubah(e); });

  document.querySelector("[data-tambah-bagian]").addEventListener("click", function () {
    var sec = blokBagian({ id: "", judul: "", bobot: "", butir: [] }, true);
    daftarBagian.appendChild(sec);
    sec.querySelector('[data-bag="id"]').focus();
    berubah();
  });

  // ---- simpan ----
  // Sukses: editor tetap terbuka, formulir dibangun ulang dari rubrik tersimpan (butir baru menjadi id
  // tetap) dan versi barunya menjadi versi dasar simpan berikutnya. 409: rubrik berubah di tempat lain;
  // isian pengguna dibiarkan apa adanya agar bisa disalin, Simpan nonaktif sampai halaman dimuat ulang.
  form.addEventListener("submit", function (e) {
    e.preventDefault();
    if (tombolSimpan.disabled) return;
    clearTimeout(tunda);
    tombolSimpan.disabled = true;
    pesanSimpan.textContent = "Menyimpan...";
    var isi = muatan();
    isi.versi_dasar = versiDasar;
    window.Menilai.kirim(form.getAttribute("data-simpan"), { json: isi }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (d) {
        if (r.ok && d.ok) {
          versiDasar = d.versi;
          form.setAttribute("data-versi-dasar", d.versi);
          if (inputVersi) inputVersi.value = d.versi;
          kotor = false; formBerubah = false; yamlBerubah = false;
          catatIdAwal(d.data);
          bangun(d.data);
          yaml.value = d.yaml;
          jumlahLokal();
          var jam = new Date().toLocaleTimeString("id-ID", { hour: "2-digit", minute: "2-digit" });
          elTersimpan.textContent = "";
          elTersimpan.appendChild(document.createTextNode("✓ Disimpan pukul " + jam +
            ". Berlaku untuk batch berikutnya. "));
          elTersimpan.appendChild(el("a", { href: d.url, teks: "Kembali ke daftar rubrik" }));
          elTersimpan.hidden = false;
          periksa(muatan());
          return;
        }
        if (r.status === 409 && d.galat) {
          bentrok = d.galat[0];
          kotor = true;
          periksa(muatan());  // total tetap terhitung; tampilkan() menjaga pesan bentrok di atas
          return;
        }
        if (d.galat) { tampilkan({ ok: false, galat: d.galat, total: null, per_bagian: [] }); periksa(muatan()); return; }
        tombolSimpan.disabled = false;
        pesanSimpan.textContent = typeof d.detail === "string" ? d.detail : "Gagal menyimpan (" + r.status + ").";
      });
    }).catch(function () {
      tombolSimpan.disabled = false;
      pesanSimpan.textContent = "Server tidak bisa dihubungi; rubrik belum disimpan.";
    });
  });
  window.addEventListener("beforeunload", function (e) {
    if (kotor) { e.preventDefault(); e.returnValue = ""; }
  });

  bangun(awal);
  tampilTab(tab, false);
  form.querySelector("[data-tab-editor]").hidden = false;
  if (tab === "yaml") yamlBerubah = true;  // kiriman YAML yang ditolak: Formulir dibangun ulang darinya
  jumlahLokal();
  periksa(muatan());
})();
