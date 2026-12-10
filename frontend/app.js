"use strict";

const ROWS = ["A", "B", "C", "D"];
const SEATS_PER_ROW = 8;
const MAX_SELECTION = 4;
const REFRESH_INTERVAL_MS = 2500;
const ACCESS_TOKEN_STORAGE_KEY = "cineseat.accessToken";
const API_BASE_URL = typeof window.CINESEAT_API_URL === "string"
  ? window.CINESEAT_API_URL.replace(/\/+$/, "")
  : "";
const TAKEN_STATUSES = new Set(["BROKEN", "HOLD", "HELD", "SOLD", "BOOKED"]);
const VALID_API_STATUSES = new Set(["AVAILABLE", "BROKEN", "HOLD", "HELD", "SOLD", "BOOKED"]);
const currency = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  minimumFractionDigits: 2,
});

const grid = document.querySelector("#seat-grid");
const notice = document.querySelector("#notice");
const selectedSeatsElement = document.querySelector("#selected-seats");
const selectionCountElement = document.querySelector("#selection-count");
const totalPriceElement = document.querySelector("#total-price");
const holdButton = document.querySelector("#hold-button");
const activeHoldElement = document.querySelector("#active-hold");
const confirmButton = document.querySelector("#confirm-button");
const cancelButton = document.querySelector("#cancel-button");
const countdownElement = document.querySelector("#countdown");
const heldSeatsElement = document.querySelector("#held-seats");
const lonelyWarning = document.querySelector("#lonely-warning");
const authPanel = document.querySelector("#auth-panel");
const authForm = document.querySelector("#auth-form");
const authEmail = document.querySelector("#auth-email");
const authPassword = document.querySelector("#auth-password");
const loginButton = document.querySelector("#login-button");
const registerButton = document.querySelector("#register-button");
const logoutButton = document.querySelector("#logout-button");
const bookingLayout = document.querySelector("#booking-layout");

const inventory = new Map();
for (const row of ROWS) {
  for (let number = 1; number <= SEATS_PER_ROW; number += 1) {
    const id = `${row}${number}`;
    inventory.set(id, { id, row, seat: number, price: null, status: "BROKEN" });
  }
}

let selectedSeatIds = [];
let activeHold = null;
let requestInProgress = false;
let refreshTimer = null;
let accessToken = sessionStorage.getItem(ACCESS_TOKEN_STORAGE_KEY);

class ApiError extends Error {
  constructor(status, code, message) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

function showNotice(message, type = "info") {
  notice.textContent = message;
  notice.className = `notice notice-${type}`;
  notice.hidden = !message;
}

function canonicalSeat(seat) {
  if (!seat || typeof seat !== "object") return null;
  const { id, row, seat: number, price, status } = seat;
  if (
    typeof id !== "string"
    || !ROWS.includes(row)
    || !Number.isInteger(number)
    || number < 1
    || number > SEATS_PER_ROW
    || id !== `${row}${number}`
    || typeof price !== "number"
    || !Number.isFinite(price)
    || price < 0
    || typeof status !== "string"
    || !VALID_API_STATUSES.has(status.toUpperCase())
  ) {
    return null;
  }
  const normalizedStatus = status.toUpperCase();
  return {
    id,
    row,
    seat: number,
    price,
    status: normalizedStatus === "HELD" ? "HOLD"
      : normalizedStatus === "BOOKED" ? "SOLD"
        : normalizedStatus,
  };
}

function applySeatData(seats) {
  if (!Array.isArray(seats)) {
    throw new Error("The seats response did not contain a valid seat list.");
  }

  const nextInventory = new Map();
  for (const [id, seat] of inventory) {
    nextInventory.set(id, { ...seat, status: "BROKEN" });
  }
  const seen = new Set();
  const duplicates = new Set();

  for (const item of seats) {
    const seat = canonicalSeat(item);
    if (!seat) continue;
    if (seen.has(seat.id)) {
      duplicates.add(seat.id);
      continue;
    }
    seen.add(seat.id);
    nextInventory.set(seat.id, seat);
  }
  for (const id of duplicates) {
    nextInventory.set(id, { ...nextInventory.get(id), status: "BROKEN", price: null });
  }

  let inventoryChanged = false;
  for (const [id, nextSeat] of nextInventory) {
    const currentSeat = inventory.get(id);
    if (
      currentSeat.status !== nextSeat.status
      || currentSeat.price !== nextSeat.price
    ) {
      inventoryChanged = true;
      break;
    }
  }

  inventory.clear();
  for (const [id, seat] of nextInventory) inventory.set(id, seat);
  const previousSelection = selectedSeatIds.length;
  selectedSeatIds = selectedSeatIds.filter((id) => inventory.get(id)?.status === "AVAILABLE");
  const selectionChanged = selectedSeatIds.length !== previousSelection;
  if (selectionChanged) {
    showNotice("A selected seat is no longer available. Your selection has been updated.", "warning");
  }
  if (inventoryChanged || selectionChanged) render();
}

function apiErrorMessage(status, serverMessage) {
  const messages = {
    400: "The request was not accepted. Review your seats and try again.",
    403: "This hold belongs to a different user and cannot be changed here.",
    409: "One or more seats are no longer available. The seat map has been refreshed.",
    410: "This hold has expired. Please select seats again.",
  };
  return serverMessage ? `${messages[status] || "The request could not be completed."} ${serverMessage}` :
    messages[status] || `The request failed with HTTP ${status}.`;
}

function setAuthenticated(value) {
  authPanel.hidden = value;
  bookingLayout.hidden = !value;
  logoutButton.hidden = !value;
}

async function apiRequest(path, options = {}, requiresAuthentication = true) {
  let response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...options,
      headers: {
        ...(requiresAuthentication && accessToken
          ? { Authorization: `Bearer ${accessToken}` }
          : {}),
        ...(options.body ? { "Content-Type": "application/json" } : {}),
        ...options.headers,
      },
    });
  } catch (error) {
    throw new Error("Could not reach CineSeat. Check that the booking service is running and try again.");
  }

  let payload = null;
  const responseText = await response.text();
  if (responseText) {
    try {
      payload = JSON.parse(responseText);
    } catch (error) {
      payload = { detail: responseText };
    }
  }
  if (!response.ok) {
    if (response.status === 401 && requiresAuthentication) {
      accessToken = null;
      sessionStorage.removeItem(ACCESS_TOKEN_STORAGE_KEY);
      setAuthenticated(false);
    }
    const detail = payload?.detail;
    const code = typeof detail === "object" && detail !== null ? detail.code : "";
    const message = typeof detail === "object" && detail !== null
      ? detail.message
      : typeof detail === "string" ? detail : "";
    throw new ApiError(response.status, code, apiErrorMessage(response.status, message));
  }

  return payload;
}

async function authenticate(path, successMessage) {
  const credentials = {
    email: authEmail.value.trim(),
    password: authPassword.value,
  };
  try {
    const result = await apiRequest(path, {
      method: "POST",
      body: JSON.stringify(credentials),
    }, false);
    if (typeof result?.accessToken !== "string") {
      throw new Error("The authentication service returned an invalid response.");
    }
    accessToken = result.accessToken;
    sessionStorage.setItem(ACCESS_TOKEN_STORAGE_KEY, accessToken);
    authPassword.value = "";
    setAuthenticated(true);
    showNotice(successMessage, "success");
    await refreshSeats();
    scheduleRefresh();
  } catch (error) {
    showNotice(error.message || "Authentication could not be completed.", "error");
  }
}

async function refreshSeats() {
  try {
    const payload = await apiRequest("/seats");
    applySeatData(payload?.seats);
  } catch (error) {
    showNotice(error.message || "Seats could not be refreshed.", "error");
  }
}

function scheduleRefresh() {
  if (!accessToken) return;
  window.clearTimeout(refreshTimer);
  refreshTimer = window.setTimeout(async () => {
    await refreshSeats();
    scheduleRefresh();
  }, REFRESH_INTERVAL_MS);
}

function isTaken(status) {
  return TAKEN_STATUSES.has(status);
}

function lonelySeats(statuses) {
  const lonely = new Set();
  for (const row of ROWS) {
    for (let number = 1; number <= SEATS_PER_ROW; number += 1) {
      if (statuses.get(`${row}${number}`) !== "AVAILABLE") continue;
      const leftTaken = number > 1 && isTaken(statuses.get(`${row}${number - 1}`));
      const rightTaken = number < SEATS_PER_ROW && isTaken(statuses.get(`${row}${number + 1}`));
      if (
        (number === 1 && rightTaken)
        || (number === SEATS_PER_ROW && leftTaken)
        || (number > 1 && number < SEATS_PER_ROW && leftTaken && rightTaken)
      ) {
        lonely.add(`${row}${number}`);
      }
    }
  }
  return lonely;
}

function getNewLonelySeats() {
  const before = new Map(Array.from(inventory, ([id, seat]) => [id, seat.status]));
  const after = new Map(before);
  for (const id of selectedSeatIds) {
    after.set(id, "HOLD");
  }
  const previouslyLonely = lonelySeats(before);
  return Array.from(lonelySeats(after)).filter((id) => !previouslyLonely.has(id));
}

function updateLonelyWarning() {
  const newLonelySeats = getNewLonelySeats();
  if (newLonelySeats.length) {
    lonelyWarning.textContent = `This selection would leave ${newLonelySeats.join(", ")} isolated. Choose a different combination.`;
    lonelyWarning.hidden = false;
  } else {
    lonelyWarning.textContent = "";
    lonelyWarning.hidden = true;
  }
  return newLonelySeats.length > 0;
}

function statusLabel(seat) {
  if (selectedSeatIds.includes(seat.id)) return "Selected";
  if (seat.status === "AVAILABLE") return "Available";
  if (seat.status === "HOLD") return "Held";
  if (seat.status === "SOLD") return "Booked";
  return "Broken";
}

function renderGrid() {
  grid.replaceChildren();
  for (const row of ROWS) {
    const rowElement = document.createElement("div");
    rowElement.className = "seat-row";
    rowElement.setAttribute("role", "group");
    rowElement.setAttribute("aria-label", `Row ${row}`);

    const rowLabel = document.createElement("span");
    rowLabel.className = "row-label";
    rowLabel.textContent = row;
    rowElement.append(rowLabel);

    const seatsElement = document.createElement("div");
    seatsElement.className = "row-seats";
    for (let number = 1; number <= SEATS_PER_ROW; number += 1) {
      const seat = inventory.get(`${row}${number}`);
      const selected = selectedSeatIds.includes(seat.id);
      const state = selected ? "selected" : seat.status.toLowerCase() === "available"
        ? "available" : seat.status === "HOLD" ? "held"
          : seat.status === "SOLD" ? "booked" : "broken";
      const button = document.createElement("button");
      button.type = "button";
      button.className = `seat ${state}`;
      button.textContent = String(number);
      button.setAttribute("aria-label", `${seat.id}, ${statusLabel(seat)}${seat.price === null ? "" : `, ${currency.format(seat.price)}`}`);
      button.setAttribute("aria-pressed", String(selected));
      button.disabled = seat.status !== "AVAILABLE" && !selected || Boolean(activeHold) || requestInProgress;
      button.dataset.seatId = seat.id;
      button.addEventListener("click", () => toggleSeat(seat.id));
      seatsElement.append(button);
    }
    rowElement.append(seatsElement);
    grid.append(rowElement);
  }
}

function renderSummary() {
  selectionCountElement.textContent = `${selectedSeatIds.length} / ${MAX_SELECTION}`;
  selectedSeatsElement.replaceChildren();
  if (selectedSeatIds.length === 0) {
    const empty = document.createElement("p");
    empty.className = "empty-selection";
    empty.textContent = "Your selected seats will appear here.";
    selectedSeatsElement.append(empty);
  } else {
    for (const id of selectedSeatIds) {
      const chip = document.createElement("span");
      chip.className = "seat-chip";
      chip.textContent = id;
      selectedSeatsElement.append(chip);
    }
  }
  const total = selectedSeatIds.reduce((sum, id) => sum + (inventory.get(id)?.price || 0), 0);
  totalPriceElement.textContent = currency.format(total);
  const hasLonelyWarning = updateLonelyWarning();
  holdButton.disabled = selectedSeatIds.length === 0 || hasLonelyWarning || Boolean(activeHold) || requestInProgress;
  activeHoldElement.hidden = !activeHold;
  if (activeHold) {
    heldSeatsElement.textContent = `Held seats: ${activeHold.seatIds.join(", ")}`;
    confirmButton.disabled = requestInProgress;
    cancelButton.disabled = requestInProgress;
  }
}

function render() {
  renderGrid();
  renderSummary();
}

function toggleSeat(id) {
  if (activeHold || requestInProgress) return;
  const seat = inventory.get(id);
  if (!seat || seat.status !== "AVAILABLE") return;
  if (selectedSeatIds.includes(id)) {
    selectedSeatIds = selectedSeatIds.filter((seatId) => seatId !== id);
    showNotice("");
  } else if (selectedSeatIds.length >= MAX_SELECTION) {
    showNotice("You can select up to 4 seats per hold.", "warning");
  } else {
    selectedSeatIds = [...selectedSeatIds, id];
    showNotice("");
  }
  render();
}

function setRequestInProgress(value) {
  requestInProgress = value;
  render();
}

async function createHold() {
  if (requestInProgress || activeHold || selectedSeatIds.length === 0) return;
  if (updateLonelyWarning()) {
    showNotice("Choose a different combination to avoid leaving a lonely seat.", "warning");
    return;
  }
  const seatIds = [...selectedSeatIds];
  setRequestInProgress(true);
  try {
    const hold = await apiRequest("/holds", {
      method: "POST",
      body: JSON.stringify({ seatIds }),
    });
    if (
      typeof hold?.holdId !== "string"
      || typeof hold?.expiresAt !== "string"
      || !Number.isFinite(Date.parse(hold.expiresAt))
    ) {
      throw new Error("The booking service returned an invalid hold response.");
    }
    activeHold = { holdId: hold.holdId, expiresAt: Date.parse(hold.expiresAt), seatIds };
    selectedSeatIds = [];
    showNotice("Your seats are held. Confirm your booking before the timer ends.", "success");
    render();
    updateCountdown();
    await refreshSeats();
  } catch (error) {
    showNotice(error.message || "Your seats could not be held.", "error");
    if (error.status === 409) await refreshSeats();
    render();
  } finally {
    setRequestInProgress(false);
  }
}

function handleExpiredHold() {
  if (!activeHold) return;
  activeHold = null;
  selectedSeatIds = [];
  showNotice("Your two-minute hold has expired. The seats have been released; select seats to try again.", "warning");
  render();
  refreshSeats();
}

function updateCountdown() {
  if (!activeHold) return;
  const secondsRemaining = Math.ceil((activeHold.expiresAt - Date.now()) / 1000);
  if (secondsRemaining <= 0) {
    countdownElement.textContent = "00:00";
    handleExpiredHold();
    return;
  }
  const minutes = Math.floor(secondsRemaining / 60);
  const seconds = secondsRemaining % 60;
  countdownElement.textContent = `${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}`;
}

async function confirmHold() {
  if (requestInProgress || !activeHold) return;
  if (activeHold.expiresAt <= Date.now()) {
    handleExpiredHold();
    return;
  }
  const holdId = activeHold.holdId;
  setRequestInProgress(true);
  try {
    await apiRequest(`/holds/${encodeURIComponent(holdId)}/confirm`, { method: "POST" });
    activeHold = null;
    showNotice("Booking confirmed. Enjoy the show!", "success");
    await refreshSeats();
  } catch (error) {
    showNotice(error.message || "Your booking could not be confirmed.", "error");
    if (error.status === 410) {
      activeHold = null;
      await refreshSeats();
    } else if (error.status === 409) {
      await refreshSeats();
    }
  } finally {
    setRequestInProgress(false);
  }
}

async function cancelHold() {
  if (requestInProgress || !activeHold) return;
  const holdId = activeHold.holdId;
  setRequestInProgress(true);
  try {
    await apiRequest(`/holds/${encodeURIComponent(holdId)}`, { method: "DELETE" });
    activeHold = null;
    showNotice("Your hold was cancelled and the seats are available again.", "success");
    await refreshSeats();
  } catch (error) {
    showNotice(error.message || "Your hold could not be cancelled.", "error");
    if (error.status === 410) {
      activeHold = null;
      await refreshSeats();
    }
  } finally {
    setRequestInProgress(false);
  }
}

holdButton.addEventListener("click", createHold);
confirmButton.addEventListener("click", confirmHold);
cancelButton.addEventListener("click", cancelHold);
authForm.addEventListener("submit", (event) => {
  event.preventDefault();
  authenticate("/auth/login", "You are signed in and can book seats.");
});
registerButton.addEventListener("click", () => {
  if (!authForm.reportValidity()) return;
  authenticate("/auth/register", "Your account is ready and you are signed in.");
});
logoutButton.addEventListener("click", () => {
  window.clearTimeout(refreshTimer);
  refreshTimer = null;
  accessToken = null;
  sessionStorage.removeItem(ACCESS_TOKEN_STORAGE_KEY);
  activeHold = null;
  selectedSeatIds = [];
  setAuthenticated(false);
  showNotice("You have signed out.", "info");
});

setAuthenticated(Boolean(accessToken));
render();
if (accessToken) refreshSeats().finally(scheduleRefresh);
window.setInterval(updateCountdown, 1000);
