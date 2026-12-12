// Start a visit: ask the phone where it is and offer the shops nearby (OpenStreetMap).
// Without a location (no permission, or a plain-http address) the name can be typed,
// or left empty: the first video's own GPS names the visit later.
(function () {
  var label = document.getElementById("where-label");
  var name = document.getElementById("store");
  var near = document.getElementById("near");
  if (!navigator.geolocation || !window.isSecureContext) { label.textContent = "Store"; return; }
  function pick(p, btn) {
    name.value = p.name;
    Array.prototype.forEach.call(near.children, function (b) { b.removeAttribute("aria-pressed"); });
    btn.setAttribute("aria-pressed", "true");
  }
  navigator.geolocation.getCurrentPosition(function (pos) {
    var c = pos.coords;
    document.getElementById("lat").value = c.latitude;
    document.getElementById("lon").value = c.longitude;
    fetch("/places?lat=" + c.latitude + "&lon=" + c.longitude).then(function (r) {
      return r.json();
    }).then(function (j) {
      var ps = j.places || [];
      label.textContent = ps.length ? "You're at" : "Store";
      ps.forEach(function (p, i) {
        var b = document.createElement("button");
        b.type = "button";
        b.textContent = p.name + " · " + (p.m < 1000 ? p.m + " m" : (p.m / 1609).toFixed(1) + " mi");
        b.addEventListener("click", function () { pick(p, b); });
        near.appendChild(b);
        if (i === 0 && !name.value) pick(p, b);
      });
    }).catch(function () { label.textContent = "Store"; });
  }, function () { label.textContent = "Store"; }, { enableHighAccuracy: true, timeout: 8000, maximumAge: 60000 });
})();
