/* Site JS: accessible mobile nav + dashboard sidebar toggles, destructive-action confirm,
   sticky-chrome state and reduced-motion-safe scroll reveals.
   - aria-expanded kept in sync
   - Escape closes open menus and returns focus
   - clicking outside closes
   - no animation runs when the user prefers reduced motion
*/
(function () {
  "use strict";

  document.documentElement.classList.remove("no-js");

  function ready(fn) {
    if (document.readyState !== "loading") fn();
    else document.addEventListener("DOMContentLoaded", fn);
  }

  ready(function () {
    var reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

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

    /* ---- Sticky chrome: elevate header once the page scrolls ---- */
    var header = document.querySelector(".site-header");
    if (header) {
      var syncHeader = function () {
        header.classList.toggle("is-stuck", window.scrollY > 8);
      };
      syncHeader();
      window.addEventListener("scroll", syncHeader, { passive: true });
    }

    /* ---- Scroll reveals ----
       `.reveal-ready` is added here (not in markup), so content stays visible if
       this script fails. Sections already in view are revealed immediately. */
    var revealables = document.querySelectorAll("[data-reveal]");
    if (revealables.length && "IntersectionObserver" in window && !reduceMotion.matches) {
      document.documentElement.classList.add("reveal-ready");
      var observer = new IntersectionObserver(function (entries) {
        entries.forEach(function (entry) {
          if (!entry.isIntersecting) return;
          entry.target.classList.add("is-revealed");
          observer.unobserve(entry.target);
        });
      }, { rootMargin: "0px 0px -6% 0px", threshold: 0.06 });
      revealables.forEach(function (el) { observer.observe(el); });
    }

    /* ---- Destructive-action confirmation ---- */
    

  /* ---- Password show/hide toggle ---- */
  document.querySelectorAll("[data-password-toggle]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var id = btn.getAttribute("aria-controls");
      var input = id ? document.getElementById(id) : null;
      if (!input) input = btn.parentElement.querySelector("input");
      if (!input) return;
      var showing = input.type === "text";
      input.type = showing ? "password" : "text";
      var nowShowing = input.type === "text";
      btn.setAttribute("aria-pressed", nowShowing ? "true" : "false");
      btn.setAttribute("aria-label", nowShowing ? "Hide password" : "Show password");
      var slash = btn.querySelector(".eye-slash");
      if (slash) slash.hidden = !nowShowing;
      input.focus();
    });
  });
    document.querySelectorAll("[data-confirm]").forEach(function (el) {
      el.addEventListener("click", function (e) {
        if (!window.confirm(el.getAttribute("data-confirm"))) e.preventDefault();
      });
    });
  });
})();
