/**
 * Shared frontend interactions for Smart Quiz Management System.
 */
document.addEventListener("DOMContentLoaded", () => {
  const regForm = document.getElementById("registrationForm");
  if (!regForm) return;

  const studentIdInput = document.getElementById("student_id");
  const startQuizBtn = document.getElementById("startQuizBtn");
  let isSubmitting = false;

  if (studentIdInput) {
    studentIdInput.addEventListener("input", () => {
      studentIdInput.value = studentIdInput.value.toUpperCase();
    });
  }

  regForm.addEventListener("submit", (event) => {
    if (isSubmitting) {
      event.preventDefault();
      return;
    }

    if (!regForm.checkValidity()) {
      event.preventDefault();
      event.stopPropagation();
      regForm.classList.add("was-validated");
      return;
    }

    isSubmitting = true;
    regForm.classList.add("was-validated");
    if (startQuizBtn) {
      startQuizBtn.disabled = true;
      startQuizBtn.innerHTML =
        '<span class="spinner-border spinner-border-sm me-2" role="status" aria-hidden="true"></span>Starting Quiz...';
    }
  });
});
