document.documentElement.classList.add("js-reveal");

document.addEventListener("DOMContentLoaded", function () {
  const year = document.getElementById("year");
  if (year) {
    year.textContent = new Date().getFullYear();
  }

  const revealTargets = document.querySelectorAll(".reveal");
  if (revealTargets.length) {
    if ("IntersectionObserver" in window) {
      const revealObserver = new IntersectionObserver(function (entries, observer) {
        entries.forEach(function (entry) {
          if (entry.isIntersecting) {
            entry.target.classList.add("is-visible");
            observer.unobserve(entry.target);
          }
        });
      }, { threshold: 0.12, rootMargin: "0px 0px -8% 0px" });

      revealTargets.forEach(function (target) {
        revealObserver.observe(target);
      });
    } else {
      revealTargets.forEach(function (target) {
        target.classList.add("is-visible");
      });
    }
  }

  const counters = document.querySelectorAll(".stat-number[data-target]");
  if (counters.length) {
    const reduceMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    counters.forEach(function (counter) {
      const raw = String(counter.getAttribute("data-target") || "0");
      const match = raw.match(/^\s*([^\d]*)([\d,.\s]+)([^\d]*)\s*$/);
      const target = Math.max(0, parseInt((match ? match[2] : raw).replace(/[^\d]/g, ""), 10) || 0);
      const prefix = match ? match[1] : "";
      const suffix = match ? match[3] : "";
      counter.setAttribute("data-target-number", String(target));
      counter.setAttribute("data-prefix", prefix);
      counter.setAttribute("data-suffix", suffix);

      if (reduceMotion) {
        counter.textContent = prefix + target.toLocaleString() + suffix;
      } else {
        counter.textContent = prefix + "0" + suffix;
      }
    });

    if (!reduceMotion) {
      const statsSection = document.querySelector(".stats-section");

      const runCounters = function () {
        counters.forEach(function (counter, index) {
          if (counter.dataset.animated === "true") return;
          counter.dataset.animated = "true";

          const target = Number(counter.getAttribute("data-target-number")) || 0;
          const prefix = counter.getAttribute("data-prefix") || "";
          const suffix = counter.getAttribute("data-suffix") || "";
          const duration = 1500;
          const delay = index * 120;

          window.setTimeout(function () {
            const start = performance.now();

            const step = function (now) {
              const progress = Math.min((now - start) / duration, 1);
              const eased = 1 - Math.pow(1 - progress, 3);
              counter.textContent = prefix + Math.round(target * eased).toLocaleString() + suffix;

              if (progress < 1) {
                requestAnimationFrame(step);
              } else {
                counter.textContent = prefix + target.toLocaleString() + suffix;
              }
            };

            requestAnimationFrame(step);
          }, delay);
        });
      };

      if (statsSection && "IntersectionObserver" in window) {
        const counterObserver = new IntersectionObserver(function (entries, observer) {
          entries.forEach(function (entry) {
            if (entry.isIntersecting) {
              runCounters();
              observer.disconnect();
            }
          });
        }, { threshold: 0.2 });

        counterObserver.observe(statsSection);
      } else {
        runCounters();
      }
    }
  }

  function initialiseHeroSlider() {
    const slider = document.getElementById("heroSlider");
    const dotsContainer = document.getElementById("sliderDots");
    if (!slider || !dotsContainer) return;
    const carousel = slider.closest(".hero-slider");
    const nextBtn = document.getElementById("nextSlide");
    const prevBtn = document.getElementById("prevSlide");
    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
    const slides = [];
    const dots = [];
    let currentSlide = 0;
    let slideInterval;

    function showSlide(index) {
      if (!slides.length) return;
      currentSlide = (index + slides.length) % slides.length;
      slides.forEach(function (slide, i) {
        const active = i === currentSlide;
        slide.classList.toggle("is-active", active);
        slide.setAttribute("aria-hidden", String(!active));
        slide.inert = !active;
        if (slide.tagName === "A") slide.tabIndex = active ? 0 : -1;
        dots[i].classList.toggle("is-active", active);
        dots[i].setAttribute("aria-pressed", String(active));
      });
      carousel.classList.toggle("has-flyer", slides[currentSlide].classList.contains("slide--flyer"));
    }

    function stopAutoSlide() {
      window.clearInterval(slideInterval);
    }

    function startAutoSlide() {
      stopAutoSlide();
      if (slides.length < 2 || reducedMotion.matches || document.hidden ||
          carousel.matches(":hover") || carousel.contains(document.activeElement)) return;
      slideInterval = window.setInterval(function () { showSlide(currentSlide + 1); }, 5000);
    }

    function safePageUrl(value) {
      if (!value || typeof value !== "string") return "";
      try {
        const url = new URL(value, window.location.href);
        return ["http:", "https:"].includes(url.protocol) ? url.href : "";
      } catch (error) {
        return "";
      }
    }

    function showFallback() {
      slider.replaceChildren();
      dotsContainer.replaceChildren();
      const slide = document.createElement("div");
      slide.className = "slide is-active";
      slide.setAttribute("role", "img");
      slide.setAttribute("aria-label", "EA Research Group");
      slide.style.backgroundImage = "linear-gradient(90deg, #0f2f24, #1f6b4f)";
      slider.appendChild(slide);
      if (nextBtn) nextBtn.hidden = true;
      if (prevBtn) prevBtn.hidden = true;
    }

    fetch("/api/hero/", { cache: "no-store" })
      .then(function (response) {
        if (!response.ok) throw new Error("Slideshow unavailable");
        return response.json();
      })
      .then(function (images) {
        if (!Array.isArray(images)) throw new Error("Invalid slideshow");
        images.slice(0, 9).forEach(function (image) {
          if (!image || !safePageUrl(image.src)) return;
          const destination = safePageUrl(image.url);
          const slide = document.createElement(destination ? "a" : "div");
          slide.className = "slide";
          const flyer = image.fit === "contain" || image.is_flyer === true;
          slide.classList.toggle("slide--flyer", flyer);
          slide.style.backgroundImage = "url(" + JSON.stringify(image.src) + ")";
          slide.style.backgroundPosition = image.position || "center center";
          slide.setAttribute("aria-label", image.alt || image.title || "EA Research Group highlight");
          if (destination) {
            slide.href = destination;
            const label = document.createElement("span");
            label.className = "hero-slide-link-label";
            label.textContent = "View " + (image.title || image.alt || "details");
            slide.appendChild(label);
          } else {
            slide.setAttribute("role", "img");
          }
          const index = slides.length;
          const dot = document.createElement("button");
          dot.type = "button";
          dot.className = "dot";
          dot.setAttribute("aria-label", "Go to slide " + (image.slot || index + 1));
          dot.addEventListener("click", function () {
            showSlide(index);
            startAutoSlide();
          });
          slider.appendChild(slide);
          dotsContainer.appendChild(dot);
          slides.push(slide);
          dots.push(dot);
        });
        if (!slides.length) { showFallback(); return; }
        if (nextBtn) nextBtn.hidden = slides.length < 2;
        if (prevBtn) prevBtn.hidden = slides.length < 2;
        showSlide(0);
        startAutoSlide();
      })
      .catch(showFallback);

    if (nextBtn) nextBtn.addEventListener("click", function () {
      showSlide(currentSlide + 1);
      startAutoSlide();
    });
    if (prevBtn) prevBtn.addEventListener("click", function () {
      showSlide(currentSlide - 1);
      startAutoSlide();
    });
    carousel.addEventListener("mouseenter", stopAutoSlide);
    carousel.addEventListener("mouseleave", startAutoSlide);
    carousel.addEventListener("focusin", stopAutoSlide);
    carousel.addEventListener("focusout", function () { window.setTimeout(startAutoSlide, 0); });
    document.addEventListener("visibilitychange", startAutoSlide);
    reducedMotion.addEventListener("change", startAutoSlide);
  }
  initialiseHeroSlider();

  const newsletterForm = document.querySelector(".newsletter-form");
  const newsletterMessage = document.getElementById("newsletterMessage");

  if (newsletterForm) {
    // Show a result message in the newsletter box.
    function showNewsletterMessage(text, isError) {
      if (!newsletterMessage) return;

      newsletterMessage.textContent = text;
      newsletterMessage.classList.toggle("is-error", Boolean(isError));
      newsletterMessage.classList.toggle("is-success", !isError);
      newsletterMessage.hidden = false;
    }

    newsletterForm.addEventListener("submit", function (event) {
      event.preventDefault();

      const email = newsletterForm.querySelector('input[name="email"]');

      if (!email || !email.value) return;

      // Send the email address to newsletter.php which stores it in the DB.
      fetch("/newsletter.php", {
        method: "POST",
        headers: {
          "Content-Type": "application/x-www-form-urlencoded",
          "X-CSRFToken": newsletterForm.querySelector("[name=csrfmiddlewaretoken]").value,
        },
        body: "email=" + encodeURIComponent(email.value),
      })
        .then(function (response) {
          return response.json();
        })
        .then(function (data) {
          if (data.success) {
            newsletterForm.reset();
          }

          showNewsletterMessage(data.message || "Thank you for subscribing!", !data.success);
        })
        .catch(function () {
          showNewsletterMessage("Unable to subscribe right now. Please try again later.", true);
        });
    });
  }
});
