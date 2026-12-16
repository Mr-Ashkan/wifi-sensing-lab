"use strict";

const historyElements = {
  date: document.querySelector("#history-date"),
  visits: document.querySelector("#history-visits"),
  duration: document.querySelector("#history-duration"),
  rooms: document.querySelector("#history-rooms"),
  chart: document.querySelector("#history-chart"),
  sessions: document.querySelector("#history-sessions"),
  timezone: document.querySelector("#history-timezone"),
  status: document.querySelector("#history-status"),
};

const historyReasons = {
  clear: "خروج پس از پایان حضور",
  offline: "خروج تخمینی؛ نود آفلاین",
  open: "هنوز داخل اتاق",
};

function historyTextElement(tag, className, value) {
  const element = document.createElement(tag);
  if (className) {
    element.className = className;
  }
  element.textContent = value;
  return element;
}

function formatHistoryDuration(totalSeconds) {
  const seconds = Math.max(0, Math.round(totalSeconds));
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  if (hours > 0) {
    return `${hours.toLocaleString("fa-IR")} ساعت و ${minutes.toLocaleString("fa-IR")} دقیقه`;
  }
  if (minutes > 0) {
    return `${minutes.toLocaleString("fa-IR")} دقیقه`;
  }
  return `${seconds.toLocaleString("fa-IR")} ثانیه`;
}

function formatHistoryTime(value, timezone) {
  if (!value) {
    return "هنوز داخل اتاق";
  }
  return new Intl.DateTimeFormat("fa-IR", {
    timeZone: timezone,
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  }).format(new Date(value));
}

function renderHistoryChart(hourly) {
  const maximum = Math.max(
    1,
    ...hourly.map((item) => item.occupied_room_minutes),
  );
  const columns = hourly.map((item) => {
    const column = document.createElement("div");
    column.className = "history-column";
    const bar = document.createElement("span");
    bar.className = "history-bar";
    const percentage = (item.occupied_room_minutes / maximum) * 100;
    bar.style.height = `${item.occupied_room_minutes > 0 ? Math.max(3, percentage) : 0}%`;
    bar.title = `${item.hour.toLocaleString("fa-IR")}:00 — ${item.occupied_room_minutes.toLocaleString("fa-IR")} دقیقه-اتاق`;
    const label = historyTextElement(
      "small",
      "",
      item.hour % 3 === 0 ? item.hour.toLocaleString("fa-IR") : "",
    );
    column.append(bar, label);
    return column;
  });
  historyElements.chart.replaceChildren(...columns);
}

function renderHistorySessions(sessions, timezone) {
  const rows = sessions.map((session) => {
    const row = document.createElement("tr");
    const reason = historyReasons[session.exit_reason] || session.exit_reason;
    [
      session.room_name,
      formatHistoryTime(session.entered_at, timezone),
      formatHistoryTime(session.exited_at, timezone),
      formatHistoryDuration(session.duration_seconds),
      reason,
    ].forEach((value) => row.append(historyTextElement("td", "", value)));
    if (session.open) {
      row.className = "session-open";
    }
    return row;
  });

  if (!rows.length) {
    const row = document.createElement("tr");
    const cell = historyTextElement(
      "td",
      "empty-cell",
      "در این روز حضور ثبت‌شده‌ای وجود ندارد.",
    );
    cell.colSpan = 5;
    row.append(cell);
    historyElements.sessions.replaceChildren(row);
  } else {
    historyElements.sessions.replaceChildren(...rows);
  }
}

function renderHistory(history) {
  historyElements.date.value = history.date;
  historyElements.visits.textContent =
    history.summary.visits.toLocaleString("fa-IR");
  historyElements.duration.textContent = formatHistoryDuration(
    history.summary.occupied_seconds,
  );
  historyElements.rooms.textContent =
    history.summary.rooms_with_presence.toLocaleString("fa-IR");
  historyElements.timezone.textContent = `منطقهٔ زمانی: ${history.timezone}`;
  historyElements.status.textContent = "به‌روز";
  renderHistoryChart(history.hourly);
  renderHistorySessions(history.sessions, history.timezone);
}

async function refreshHistory(selectedDate = "") {
  historyElements.status.textContent = "در حال دریافت";
  const query = selectedDate
    ? `?date=${encodeURIComponent(selectedDate)}`
    : "";
  try {
    const response = await fetch(`/api/v1/history${query}`, {
      cache: "no-store",
    });
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}`);
    }
    renderHistory(await response.json());
  } catch (error) {
    historyElements.status.textContent = "خطا در دریافت تاریخچه";
    console.error(error);
  }
}

historyElements.date.addEventListener("change", () => {
  refreshHistory(historyElements.date.value);
});
refreshHistory();
window.setInterval(
  () => refreshHistory(historyElements.date.value),
  30000,
);
