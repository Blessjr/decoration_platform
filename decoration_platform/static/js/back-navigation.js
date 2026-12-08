document.addEventListener("DOMContentLoaded", function () {
  var button = document.getElementById("global-back-button");
  if (!button) return;

  function appropriateFallback() {
    var fallback = button.getAttribute("data-back-fallback") || "/";
    var portal = document.body ? document.body.getAttribute("data-portal") || "" : "";
    var kitchenPath = window.location.pathname.indexOf("/imma-exotic-kitchen/") === 0;

    if (kitchenPath) return fallback;
    if (portal === "client") return fallback || "/client/";
    if (portal === "owner") return fallback || "/owner/";
    if (portal === "admin") return fallback || "/admin-panel/";
    if (portal === "kitchen-client") return fallback || "/imma-exotic-kitchen/client/";
    if (portal === "kitchen-owner") return fallback || "/imma-exotic-kitchen/owner/";
    if (portal === "kitchen-admin") return fallback || "/imma-exotic-kitchen/admin/";
    return fallback || "/";
  }

  button.addEventListener("click", function () {
    if (window.history && window.history.length > 1) {
      window.history.back();
      return;
    }
    window.location.assign(appropriateFallback());
  });
});
