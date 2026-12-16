// A form marked data-save has no Save button: it is sent when its field is changed (or on
// the keyboard's Done), once.
(function () {
  Array.prototype.forEach.call(document.querySelectorAll("form[data-save]"), function (f) {
    var sent = false;
    f.addEventListener("submit", function (e) {
      if (sent) { e.preventDefault(); e.stopPropagation(); }
      sent = true;
    });
    f.addEventListener("change", function () { if (!sent) f.requestSubmit(); });
  });
})();
