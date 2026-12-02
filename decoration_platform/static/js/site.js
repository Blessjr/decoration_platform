/* Site JS: accessible mobile nav + dashboard sidebar toggles, destructive-action confirm.
   - aria-expanded kept in sync
   - Escape closes open menus and returns focus
   - clicking outside closes
   - reduced-motion friendly (no JS animation)
*/
(function () {
  "use strict";

  document.documentElement.classList.remove("no-js");

  function ready(fn) {
    if (document.readyState !== "loading") fn();
    else document.addEventListener("DOMContentLoaded", fn);
  }

  ready(function () {
    /* ---- Public site mobile navigation ---- */
    var navBtn = document.querySelector(".nav-toggle");
    var nav = document.getElementById("site-nav");
    if (navBtn && nav) {
      var closeNav = function () {
        nav.classList.remove("open");
        navBtn.setAttribute("aria-expanded", "false");
      };
      var openNav = function () {
        nav.classList.add("open");
        navBtn.setAttribute("aria-expanded", "true");
      };
      navBtn.addEventListener("click", function () {
        if (nav.classList.contains("open")) closeNav(); else openNav();
      });
      // Close after choosing a destination
      nav.querySelectorAll("a").forEach(function (a) {
        a.addEventListener("click", closeNav);
      });
      // Escape closes + restores focus
      nav.addEventListener("keydown", function (e) {
        if (e.key === "Escape") { closeNav(); navBtn.focus(); }
      });
      document.addEventListener("keydown", function (e) {
        if (e.key === "Escape" && nav.classList.contains("open")) { closeNav(); navBtn.focus(); }
      });
      // Click outside closes
      document.addEventListener("click", function (e) {
        if (nav.classList.contains("open") && !nav.contains(e.target) && e.target !== navBtn && !navBtn.contains(e.target)) closeNav();
      });
    }

    /* ---- Dashboard sidebar ---- */
    var menuBtn = document.querySelector(".menu-btn");
    var sidebar = document.getElementById("sidebar");
    var backdrop = document.querySelector("[data-sidebar-backdrop]");
    if (menuBtn && sidebar) {
      var closeSidebar = function () {
        sidebar.classList.remove("open");
        menuBtn.setAttribute("aria-expanded", "false");
        menuBtn.setAttribute("aria-label", "Open menu");
        if (backdrop) { backdrop.hidden = true; }
        document.body.classList.remove("sidebar-open");
      };
      var openSidebar = function () {
        sidebar.classList.add("open");
        menuBtn.setAttribute("aria-expanded", "true");
        menuBtn.setAttribute("aria-label", "Close menu");
        if (backdrop) { backdrop.hidden = false; }
        document.body.classList.add("sidebar-open");
        var firstLink = sidebar.querySelector("a, button");
        if (firstLink) firstLink.focus();
      };
      menuBtn.addEventListener("click", function () {
        if (sidebar.classList.contains("open")) closeSidebar(); else openSidebar();
      });
      if (backdrop) backdrop.addEventListener("click", closeSidebar);
      document.addEventListener("keydown", function (e) {
        if (e.key === "Escape" && sidebar.classList.contains("open")) { closeSidebar(); menuBtn.focus(); }
      });
      sidebar.querySelectorAll("a").forEach(function (a) {
        a.addEventListener("click", function () {
          if (window.matchMedia("(max-width: 900px)").matches) closeSidebar();
        });
      });
    }

    /* ---- Destructive-action confirmation ---- */
    document.querySelectorAll("[data-confirm]").forEach(function (el) {
      el.addEventListener("click", function (e) {
        if (!window.confirm(el.getAttribute("data-confirm"))) e.preventDefault();
      });
    });
  });
})();
