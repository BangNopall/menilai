// JS vanila tanpa dependensi: progres SSE dan konfirmasi tombol.
(function () {
  var box = document.getElementById("progres");
  if (box) {
    var bar = document.getElementById("bar");
    var teks = document.getElementById("teks-progres");
    var es = new EventSource(box.dataset.url);
    var set = function (d) {
      bar.max = d.total || 1;
      bar.value = d.done;
      teks.textContent = d.done + "/" + d.total + " butir";
    };
    es.onmessage = function (e) { set(JSON.parse(e.data)); };
    es.addEventListener("selesai", function (e) { es.close(); set(JSON.parse(e.data)); location.reload(); });
    es.addEventListener("gagal", function (e) {
      es.close();
      var d = JSON.parse(e.data);
      teks.textContent = "Gagal: " + d.pesan;
      box.classList.add("gagal");
    });
  }
  document.addEventListener("click", function (e) {
    var t = e.target.closest("[data-konfirmasi]");
    if (t && !window.confirm(t.dataset.konfirmasi)) e.preventDefault();
  });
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
