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
