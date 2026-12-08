document.addEventListener("DOMContentLoaded", function () {
  var button = document.querySelector(".food-mobile-menu");
  var nav = document.getElementById("food-nav");
  if (!button || !nav) return;
  button.addEventListener("click", function () {
    var expanded = button.getAttribute("aria-expanded") === "true";
    button.setAttribute("aria-expanded", expanded ? "false" : "true");
    button.textContent = expanded ? "Menu" : "Close";
    nav.classList.toggle("open", !expanded);
  });
  nav.addEventListener("click", function (event) {
    if (event.target.closest("a")) {
      button.setAttribute("aria-expanded", "false");
      button.textContent = "Menu";
      nav.classList.remove("open");
    }
  });
});


document.addEventListener("DOMContentLoaded", function () {
  document.querySelectorAll("[data-print]").forEach(function (button) {
    button.addEventListener("click", function () { window.print(); });
  });
});
