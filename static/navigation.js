/* Shared public navigation: one owner for mobile and desktop disclosures. */
(function () {
  "use strict";

  function initialiseNavigation() {
    var header = document.querySelector(".site-header");
    if (!header || header.classList.contains("navigation-ready")) return;

    var toggle = header.querySelector(".menu-toggle");
    var navigation = header.querySelector(".main-nav");
    if (!toggle || !navigation) return;

    var mobile = window.matchMedia("(max-width: 1024px)");
    var dropdowns = Array.from(navigation.querySelectorAll(".nav-dropdown"));

    function setDropdown(dropdown, open) {
      dropdown.classList.toggle("is-open", open);
      var parent = dropdown.querySelector(".nav-parent");
      if (parent) parent.setAttribute("aria-expanded", String(open));
    }

    function closeDropdowns(except) {
      dropdowns.forEach(function (dropdown) {
        if (dropdown !== except) setDropdown(dropdown, false);
      });
    }

    function setNavigation(open) {
      var mobileOpen = mobile.matches && open;
      navigation.classList.toggle("is-open", mobileOpen);
      toggle.setAttribute("aria-expanded", String(mobileOpen));
      navigation.setAttribute("aria-hidden", String(mobile.matches && !mobileOpen));
      if (!mobileOpen) closeDropdowns();
    }

    function openDropdown(dropdown) {
      closeDropdowns(dropdown);
      setDropdown(dropdown, true);
    }

    toggle.addEventListener("click", function () {
      setNavigation(!navigation.classList.contains("is-open"));
    });

    dropdowns.forEach(function (dropdown) {
      var parent = dropdown.querySelector(".nav-parent");
      if (!parent) return;

      parent.addEventListener("click", function (event) {
        event.preventDefault();
        var open = !dropdown.classList.contains("is-open");
        closeDropdowns();
        setDropdown(dropdown, open);
      });

      dropdown.addEventListener("mouseenter", function () {
        if (!mobile.matches) openDropdown(dropdown);
      });

      dropdown.addEventListener("mouseleave", function () {
        if (!mobile.matches && !dropdown.contains(document.activeElement)) {
          setDropdown(dropdown, false);
        }
      });

      dropdown.addEventListener("focusin", function () {
        if (!mobile.matches) openDropdown(dropdown);
      });

      dropdown.addEventListener("focusout", function (event) {
        if (!mobile.matches && !dropdown.contains(event.relatedTarget)) {
          setDropdown(dropdown, false);
        }
      });
    });

    navigation.addEventListener("click", function (event) {
      if (event.target.closest("a")) setNavigation(false);
    });

    document.addEventListener("click", function (event) {
      if (!navigation.contains(event.target) && !toggle.contains(event.target)) setNavigation(false);
    });

    document.addEventListener("focusin", function (event) {
      if (!navigation.contains(event.target) && !toggle.contains(event.target)) setNavigation(false);
    });

    header.addEventListener("keydown", function (event) {
      if (event.key !== "Escape") return;
      var dropdown = event.target.closest(".nav-dropdown.is-open");
      var menuOpen = navigation.classList.contains("is-open");
      if (!dropdown && !menuOpen) return;
      event.preventDefault();
      if (mobile.matches) {
        toggle.focus();
      } else if (dropdown) {
        var parent = dropdown.querySelector(".nav-parent");
        if (parent) parent.focus();
      }
      setNavigation(false);
    });

    function resetNavigation() {
      setNavigation(false);
    }

    if (mobile.addEventListener) {
      mobile.addEventListener("change", resetNavigation);
    } else {
      mobile.addListener(resetNavigation);
    }

    header.classList.add("navigation-ready");
    resetNavigation();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initialiseNavigation);
  } else {
    initialiseNavigation();
  }
}());
