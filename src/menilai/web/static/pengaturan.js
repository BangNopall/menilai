// Halaman Pengaturan: simpan lewat Menilai.kirim (header X-Menilai: 1). Teks dari server hanya lewat textContent.
(function () {
  var form = document.querySelector("[data-form-pengaturan]");
  if (!form) return;  // Menilai.kirim (app.js) dimuat setelah skrip ini; dipakai saat klik, bukan saat dimuat
  var pilih = form.querySelector("[data-pilih-model]");
  var lain = form.querySelector("[data-model-lain]");
  var status = form.querySelector("[data-status]");
  var umum = form.querySelector("[data-galat-umum]");
  var tombol = form.querySelector("[data-simpan]");

  var sinkron = function () {
    if (!pilih || !lain) return;
    var aktif = pilih.options[pilih.selectedIndex].text.indexOf("Model lain") === 0;
    lain.hidden = !aktif;
    lain.querySelector("input").required = aktif;
  };
  if (pilih) { pilih.addEventListener("change", sinkron); sinkron(); }

  var namaModel = function () {
    if (pilih && lain && !lain.hidden) return lain.querySelector("input").value;
    return form.elements.model.value;
  };
  var bersihkan = function () {
    umum.hidden = true; umum.textContent = "";
    Array.prototype.forEach.call(form.querySelectorAll("[data-galat]"), function (e) { e.hidden = true; e.textContent = ""; });
    Array.prototype.forEach.call(form.querySelectorAll("[aria-invalid]"), function (e) { e.removeAttribute("aria-invalid"); });
  };
  var tampilkan = function (galat, pesan) {
    var pertama = null;
    Object.keys(galat || {}).forEach(function (k) {
      var e = form.querySelector('[data-galat="' + k + '"]');
      if (!e) return;
      e.textContent = "✕ " + galat[k]; e.hidden = false;
      var kolom = k === "model" && lain && !lain.hidden ? form.elements.model_lain : form.elements[k];
      if (kolom) { kolom.setAttribute("aria-invalid", "true"); if (!pertama) pertama = kolom; }
    });
    if (!pertama || pesan) { umum.textContent = pesan || "Pengaturan tidak bisa disimpan."; umum.hidden = false; }
    if (pertama) pertama.focus();
  };

  var simpan = function (nilai) {
    bersihkan();
    tombol.disabled = true;
    status.textContent = "Menyimpan...";
    return window.Menilai.kirim("/pengaturan", { json: nilai }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (d) {
        if (r.ok && d.ok) {
          status.textContent = "✓ Tersimpan. Berlaku untuk batch berikutnya.";
          return true;
        }
        status.textContent = "";
        tampilkan(d.galat, d.pesan || (r.status === 403 ? "Permintaan ditolak. Muat ulang halaman." : null));
        return false;
      });
    }).catch(function () {
      status.textContent = "";
      tampilkan({}, "Tidak bisa menghubungi server. Coba lagi.");
      return false;
    }).then(function (ok) { tombol.disabled = false; return ok; });
  };

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    if (tombol.disabled) return;
    simpan({ model: namaModel(), jobs: form.elements.jobs.value, timeout: form.elements.timeout.value,
             tenang: form.elements.tenang.checked });
  });

  var tombolBawaan = form.querySelector("[data-bawaan-tombol]");
  tombolBawaan.addEventListener("click", function () {
    if (tombol.disabled) return;
    if (!window.confirm("Kembalikan semua pengaturan ke nilai bawaan?")) return;
    var d = form.dataset;
    simpan({ model: d.bawaanModel, jobs: Number(d.bawaanJobs), timeout: d.bawaanTimeout === "" ? "" : Number(d.bawaanTimeout), tenang: d.bawaanTenang === "true" })
      .then(function (ok) {
        if (!ok) return;
        if (pilih) {
          var ada = Array.prototype.some.call(pilih.options, function (o) { return o.value === d.bawaanModel; });
          if (ada) pilih.value = d.bawaanModel;
          else { pilih.selectedIndex = pilih.options.length - 1; form.elements.model_lain.value = d.bawaanModel; }
          sinkron();
        } else { form.elements.model.value = d.bawaanModel; }
        form.elements.jobs.value = d.bawaanJobs;
        form.elements.timeout.value = d.bawaanTimeout;
        form.elements.tenang.checked = d.bawaanTenang === "true";
      });
  });
})();
