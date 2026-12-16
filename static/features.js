/* Progressive enhancements: forms remain normal Django forms without JavaScript. */
(function () {
  "use strict";

  function initialisePlantPreviews() {
    var active = null;
    var closeTimer = null;
    var containers = document.querySelectorAll("[data-plant-preview]");
    if (!containers.length) return;

    function cancelClose() {
      window.clearTimeout(closeTimer);
    }

    function closePreview() {
      cancelClose();
      if (!active) return;
      active.popup.hidden = true;
      active.name.removeAttribute("aria-describedby");
      active.name.setAttribute("aria-expanded", "false");
      active.touchReady = false;
      active = null;
    }

    function positionPreview() {
      if (!active) return;
      var rect = active.container.getBoundingClientRect();
      var cell = active.container.closest("th");
      var cellRect = cell ? cell.getBoundingClientRect() : rect;
      var row = active.container.closest("tr");
      var rowRect = row ? row.getBoundingClientRect() : rect;
      var table = active.container.closest(".plant-table");
      var tableRect = table ? table.getBoundingClientRect() : rect;
      var margin = 12;
      var viewportWidth = document.documentElement.clientWidth;
      if (viewportWidth <= 680 || (viewportWidth <= 1024 && window.innerHeight <= 650)) {
        // A readable, compact card stays in the viewport on phones instead
        // of squeezing long text into the two narrow remaining columns.
        var width = Math.min(520, viewportWidth - margin * 2);
        active.popup.style.width = width + "px";
        var popupHeight = active.popup.getBoundingClientRect().height;
        var top = Math.max(margin, Math.min(rowRect.top, window.innerHeight - popupHeight - margin));
        active.popup.style.left = (viewportWidth - width) / 2 + "px";
        active.popup.style.top = top + "px";
      } else {
        // Cover the remaining columns on the selected row, leaving the
        // complete Name column visible, including wrapped botanical names.
        var left = cellRect.right;
        var right = Math.min(tableRect.right, viewportWidth - margin);
        active.popup.style.width = Math.max(0, right - left) + "px";
        active.popup.style.left = left + window.scrollX + "px";
        var popupHeight = active.popup.getBoundingClientRect().height;
        var top = Math.max(margin, Math.min(rowRect.top, window.innerHeight - popupHeight - margin));
        active.popup.style.top = top + window.scrollY + "px";
      }
    }

    function openPreview(entry, pin) {
      if (entry.suppressed && !pin) return;
      if (pin) entry.suppressed = false;
      cancelClose();
      if (active !== entry) {
        closePreview();
        active = entry;
        entry.pinned = false;
      }
      if (pin) entry.pinned = true;
      entry.popup.hidden = false;
      entry.name.setAttribute("aria-describedby", entry.popup.id);
      entry.name.setAttribute("aria-expanded", "true");
      positionPreview();
    }

    function queueClose(entry) {
      cancelClose();
      closeTimer = window.setTimeout(function () {
        if (active !== entry || entry.pinned || entry.container.contains(document.activeElement) || entry.popup.contains(document.activeElement)) return;
        closePreview();
      }, 160);
    }

    containers.forEach(function (container) {
      var entry = {
        container: container,
        name: container.querySelector("[data-plant-preview-name]"),
        popup: container.querySelector(".plant-popover"),
        pinned: false,
        suppressed: false,
        touchClick: false,
        touchReady: false
      };
      if (!entry.name || !entry.popup) return;
      document.body.appendChild(entry.popup);
      entry.name.setAttribute("aria-controls", entry.popup.id);
      entry.name.setAttribute("aria-expanded", "false");
      entry.popup.querySelector("[data-plant-preview-close]")?.addEventListener("click", function () {
        entry.name.focus({preventScroll: true});
        entry.suppressed = true;
        closePreview();
      });
      entry.name.addEventListener("pointerenter", function (event) {
        if (event.pointerType !== "touch") {
          openPreview(entry, false);
          // The compact card covers its trigger, so it stays open until an
          // explicit dismissal rather than closing as it appears under the pointer.
          if (active === entry && (window.innerWidth <= 680 || (window.innerWidth <= 1024 && window.innerHeight <= 650))) entry.pinned = true;
        }
      });
      (entry.container.closest("th") || entry.container).addEventListener("pointerleave", function () {
        entry.suppressed = false;
        queueClose(entry);
      });
      entry.name.addEventListener("pointerdown", function (event) {
        entry.touchClick = event.pointerType === "touch";
      });
      entry.name.addEventListener("pointercancel", function () { entry.touchClick = false; });
      entry.name.addEventListener("click", function (event) {
        var touch = entry.touchClick || event.pointerType === "touch";
        entry.touchClick = false;
        if (!touch) return;
        if (active === entry && entry.touchReady) {
          entry.touchReady = false;
          return;
        }
        event.preventDefault();
        openPreview(entry, true);
        entry.touchReady = true;
      });
      container.addEventListener("focusin", function () {
        // Let a touch click complete on the name before the phone card covers
        // it; opening during focus can retarget that click and dismiss the card.
        if (entry.touchClick) return;
        entry.suppressed = false;
        openPreview(entry, false);
      });
      container.addEventListener("focusout", function () {
        queueClose(entry);
        window.setTimeout(function () {
          if (!container.contains(document.activeElement)) entry.suppressed = false;
        }, 0);
      });
      entry.popup.addEventListener("pointerenter", cancelClose);
      entry.popup.addEventListener("focusin", cancelClose);
      entry.popup.addEventListener("focusout", function () { queueClose(entry); });
      entry.popup.addEventListener("pointerleave", function () { queueClose(entry); });
      entry.popup.addEventListener("load", positionPreview, true);
    });

    document.addEventListener("click", function (event) {
      if (active && !active.container.contains(event.target) && !active.popup.contains(event.target)) closePreview();
    });
    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && active) {
        var entry = active;
        entry.name.focus({preventScroll: true});
        entry.suppressed = true;
        closePreview();
        event.preventDefault();
      }
    });
    document.addEventListener("scroll", positionPreview, true);
    window.addEventListener("resize", function () {
      positionPreview();
    });
  }

  function initialiseFeatures() {
    if (!document.body.matches(".feature-page, .team-workspace")) return;

    initialisePlantPreviews();

    var year = document.getElementById("year");
    if (year) year.textContent = String(new Date().getFullYear());

    document.querySelectorAll(".feature-form").forEach(function (form) {
      var amount = form.querySelector('input[name="amount"]');
      if (!amount) return;
      var presets = Array.from(form.querySelectorAll("[data-donation-amount]"));
      if (!presets.length) return;

      function updatePresetState() {
        presets.forEach(function (preset) {
          var selected = amount.value !== "" && Number(preset.dataset.donationAmount) === Number(amount.value);
          preset.setAttribute("aria-pressed", String(selected));
        });
      }

      presets.forEach(function (preset) {
        preset.addEventListener("click", function () {
          if (amount.disabled) return;
          amount.value = preset.dataset.donationAmount;
          amount.dispatchEvent(new Event("input", { bubbles: true }));
          amount.dispatchEvent(new Event("change", { bubbles: true }));
          amount.focus();
        });
      });
      amount.addEventListener("input", updatePresetState);
      updatePresetState();
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initialiseFeatures);
  } else {
    initialiseFeatures();
  }
}());
