document.querySelector("#f").onsubmit = async (event) => {
  event.preventDefault();
  const err = document.querySelector("#err"); err.textContent = "";
  try {
    const res = await fetch("/api/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ password: document.querySelector("#pw").value }) });
    if (res.ok) return location.reload();
    err.textContent = "Wrong password.";
  } catch { err.textContent = "Could not reach Home Agent. Try again."; }
};
