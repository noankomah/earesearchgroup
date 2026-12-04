/* Progressive enhancements: forms remain normal Django forms without JavaScript. */
(function () {
  "use strict";

  function initialiseFeatures() {
    if (!document.body.classList.contains("feature-page")) return;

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
