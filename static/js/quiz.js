/**
 * Quiz Portal Logic: navigation, status indicators, timer, confirmation & auto-submit.
 * All answers remain in memory only during the session and are graded on the Flask server.
 */
document.addEventListener("DOMContentLoaded", () => {
  const config = window.QUIZ_CONFIG;
  if (!config || !Array.isArray(config.questions) || config.questions.length === 0) {
    return;
  }

  const questions = config.questions;
  const answers = {};
  const visited = new Set([0]);
  let currentIndex = 0;
  let remainingSeconds = Number(config.remainingSeconds || 0);
  let isSubmitting = false;
  let timerInterval = null;

  const questionCounterEl = document.getElementById("questionCounter");
  const questionMarksEl = document.getElementById("questionMarks");
  const questionTextEl = document.getElementById("questionText");
  const optionsContainerEl = document.getElementById("optionsContainer");
  const paletteEl = document.getElementById("questionPalette");
  const answeredSummaryEl = document.getElementById("answeredSummary");
  const prevBtn = document.getElementById("prevBtn");
  const nextBtn = document.getElementById("nextBtn");
  const clearBtn = document.getElementById("clearBtn");
  const openSubmitModalBtn = document.getElementById("openSubmitModalBtn");
  const confirmSubmitBtn = document.getElementById("confirmSubmitBtn");
  const timerBoxEl = document.getElementById("quizTimer");
  const timerDisplayEl = document.getElementById("timerDisplay");
  const modalAnsweredEl = document.getElementById("modalAnsweredCount");
  const modalUnansweredEl = document.getElementById("modalUnansweredCount");
  const modalEl = document.getElementById("submitConfirmModal");
  const submitModal = modalEl && window.bootstrap ? new bootstrap.Modal(modalEl) : null;

  const letters = ["A", "B", "C", "D"];

  function formatTime(totalSeconds) {
    const clamped = Math.max(0, Math.floor(totalSeconds));
    const mins = Math.floor(clamped / 60);
    const secs = clamped % 60;
    return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
  }

  function updateTimerDisplay() {
    if (!timerDisplayEl || !timerBoxEl) return;
    timerDisplayEl.textContent = formatTime(remainingSeconds);
    timerBoxEl.classList.remove("timer-warning", "timer-danger");
    if (remainingSeconds <= 30) {
      timerBoxEl.classList.add("timer-danger");
    } else if (remainingSeconds <= 120) {
      timerBoxEl.classList.add("timer-warning");
    }
  }

  function getAnsweredCount() {
    return questions.filter((q) => Boolean(answers[q.id])).length;
  }

  function renderPalette() {
    if (!paletteEl) return;
    paletteEl.innerHTML = "";
    questions.forEach((q, idx) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "q-nav-btn";
      btn.textContent = String(idx + 1);
      btn.setAttribute("aria-label", `Go to question ${idx + 1}`);

      if (answers[q.id]) {
        btn.classList.add("answered");
      } else if (visited.has(idx)) {
        btn.classList.add("visited");
      }
      if (idx === currentIndex) {
        btn.classList.add("current");
      }

      btn.addEventListener("click", () => goToQuestion(idx));
      paletteEl.appendChild(btn);
    });

    if (answeredSummaryEl) {
      answeredSummaryEl.textContent = `${getAnsweredCount()} / ${questions.length} Answered`;
    }
  }

  function renderQuestion() {
    const q = questions[currentIndex];
    visited.add(currentIndex);

    if (questionCounterEl) {
      questionCounterEl.textContent = `Question ${currentIndex + 1} of ${questions.length}`;
    }
    if (questionMarksEl) {
      const marks = q.marks || 1;
      questionMarksEl.textContent = `${marks} ${marks === 1 ? "Mark" : "Marks"}`;
    }
    if (questionTextEl) {
      questionTextEl.textContent = q.question;
    }

    if (optionsContainerEl) {
      optionsContainerEl.innerHTML = "";
      q.options.forEach((opt, optIdx) => {
        const isSelected = answers[q.id] === opt;
        const label = document.createElement("label");
        label.className = `option-card${isSelected ? " selected" : ""}`;

        const radio = document.createElement("input");
        radio.type = "radio";
        radio.name = `question_${q.id}`;
        radio.value = opt;
        radio.checked = isSelected;
        radio.className = "form-check-input d-none";

        const badge = document.createElement("span");
        badge.className = "option-letter";
        badge.textContent = letters[optIdx] || String(optIdx + 1);

        const textSpan = document.createElement("span");
        textSpan.className = "fw-medium";
        textSpan.textContent = opt;

        label.appendChild(radio);
        label.appendChild(badge);
        label.appendChild(textSpan);

        label.addEventListener("click", () => {
          answers[q.id] = opt;
          renderQuestion();
        });

        optionsContainerEl.appendChild(label);
      });
    }

    if (prevBtn) {
      prevBtn.disabled = currentIndex === 0;
    }
    if (nextBtn) {
      nextBtn.disabled = currentIndex === questions.length - 1;
    }

    renderPalette();
  }

  function goToQuestion(index) {
    if (index < 0 || index >= questions.length) return;
    currentIndex = index;
    renderQuestion();
  }

  function fallbackFormSubmit(autoSubmitted) {
    const form = document.getElementById("fallbackSubmitForm");
    if (!form) return;
    const autoFlag = document.getElementById("fallbackAutoFlag");
    if (autoFlag) {
      autoFlag.value = autoSubmitted ? "true" : "false";
    }
    Object.entries(answers).forEach(([qid, val]) => {
      const input = document.createElement("input");
      input.type = "hidden";
      input.name = `q_${qid}`;
      input.value = val;
      form.appendChild(input);
    });
    form.submit();
  }

  async function submitQuiz(autoSubmitted = false) {
    if (isSubmitting) return;
    isSubmitting = true;
    if (timerInterval) {
      clearInterval(timerInterval);
    }

    if (confirmSubmitBtn) {
      confirmSubmitBtn.disabled = true;
      confirmSubmitBtn.innerHTML =
        '<span class="spinner-border spinner-border-sm me-2"></span>Submitting...';
    }
    if (openSubmitModalBtn) {
      openSubmitModalBtn.disabled = true;
    }

    try {
      const response = await fetch(config.submitUrl, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Accept: "application/json",
        },
        body: JSON.stringify({
          attempt_id: config.attemptId,
          answers,
          auto_submitted: autoSubmitted,
        }),
      });

      const data = await response.json();
      if (response.ok && data.redirect_url) {
        window.location.href = data.redirect_url;
        return;
      }
      fallbackFormSubmit(autoSubmitted);
    } catch (_err) {
      fallbackFormSubmit(autoSubmitted);
    }
  }

  if (prevBtn) {
    prevBtn.addEventListener("click", () => goToQuestion(currentIndex - 1));
  }
  if (nextBtn) {
    nextBtn.addEventListener("click", () => goToQuestion(currentIndex + 1));
  }
  if (clearBtn) {
    clearBtn.addEventListener("click", () => {
      const q = questions[currentIndex];
      delete answers[q.id];
      renderQuestion();
    });
  }
  if (openSubmitModalBtn) {
    openSubmitModalBtn.addEventListener("click", () => {
      const answeredCount = getAnsweredCount();
      const unansweredCount = questions.length - answeredCount;
      if (modalAnsweredEl) modalAnsweredEl.textContent = String(answeredCount);
      if (modalUnansweredEl) modalUnansweredEl.textContent = String(unansweredCount);
      if (submitModal) {
        submitModal.show();
      } else if (window.confirm("Are you sure you want to submit your quiz?")) {
        submitQuiz(false);
      }
    });
  }
  if (confirmSubmitBtn) {
    confirmSubmitBtn.addEventListener("click", () => submitQuiz(false));
  }

  // Initial render
  renderQuestion();
  updateTimerDisplay();

  if (remainingSeconds <= 0) {
    submitQuiz(true);
    return;
  }

  timerInterval = setInterval(() => {
    remainingSeconds -= 1;
    updateTimerDisplay();
    if (remainingSeconds <= 0) {
      clearInterval(timerInterval);
      if (submitModal) {
        submitModal.hide();
      }
      submitQuiz(true);
    }
  }, 1000);
});
