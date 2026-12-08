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

  const slider = document.getElementById("heroSlider");
  const dotsContainer = document.getElementById("sliderDots");
  const nextBtn = document.getElementById("nextSlide");
  const prevBtn = document.getElementById("prevSlide");

  let slides = [];
  let dots = [];
  let currentSlide = 0;
  let slideInterval;

  // The hero slider is populated from assets/images/hero_images/images.json,
  // an array of { "src": "...", "position": "..." } slides shown in array
  // order. The first entry is the EA logo slide (added as the opening slide).
  fetch("/api/hero/")
    .then(function (response) {
      return response.json();
    })
    .then(function (images) {
      if (!images || images.length === 0) {
        slider.innerHTML = '<div class="slide is-active" style="background-image: linear-gradient(90deg, rgba(15,47,36,0.88), rgba(15,47,36,0.45));"></div>';
        return;
      }

      images.forEach(function (image, index) {
      const slide = document.createElement("div");
      slide.className = "slide";
      slide.setAttribute("role", "img");
      slide.setAttribute("aria-label", image.alt || "EA Research Group highlight");

      slide.style.backgroundImage = `url("${image.src}")`;
      slide.style.backgroundPosition = image.position || "center center";

        if (index === 0) {
          slide.classList.add("is-active");
        }

        slider.appendChild(slide);

        const dot = document.createElement("button");
        dot.className = "dot";
        dot.setAttribute("aria-label", `Go to slide ${index + 1}`);
        dot.addEventListener("click", function () {
          showSlide(index);
          resetAutoSlide();
        });

        if (index === 0) {
          dot.classList.add("is-active");
        }

        dotsContainer.appendChild(dot);
      });

      slides = document.querySelectorAll(".slide");
      dots = document.querySelectorAll(".dot");

      startAutoSlide();
    })
    .catch(function () {
      slider.innerHTML = '<div class="slide is-active" style="background-image: linear-gradient(90deg, rgba(15,47,36,0.88), rgba(15,47,36,0.45));"></div>';
    });

  function showSlide(index) {
    if (!slides.length) return;

    slides.forEach(function (slide, i) {
      slide.classList.toggle("is-active", i === index);
    });

    dots.forEach(function (dot, i) {
      dot.classList.toggle("is-active", i === index);
    });

    currentSlide = index;
  }

  function nextSlide() {
    if (!slides.length) return;
    const next = (currentSlide + 1) % slides.length;
    showSlide(next);
  }

  function prevSlide() {
    if (!slides.length) return;
    const previous = (currentSlide - 1 + slides.length) % slides.length;
    showSlide(previous);
  }

  function startAutoSlide() {
    slideInterval = setInterval(nextSlide, 5000);
  }

  function resetAutoSlide() {
    clearInterval(slideInterval);
    startAutoSlide();
  }

  if (nextBtn) {
    nextBtn.addEventListener("click", function () {
      nextSlide();
      resetAutoSlide();
    });
  }

  if (prevBtn) {
    prevBtn.addEventListener("click", function () {
      prevSlide();
      resetAutoSlide();
    });
  }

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