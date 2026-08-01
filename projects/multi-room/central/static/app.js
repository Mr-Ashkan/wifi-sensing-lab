"use strict";

const elements = {
  buildingName: document.querySelector("#building-name"),
  buildingState: document.querySelector("#building-state"),
  occupied: document.querySelector("#occupied-count"),
  online: document.querySelector("#online-count"),
  offline: document.querySelector("#offline-count"),
  rooms: document.querySelector("#rooms"),
  events: document.querySelector("#events"),
  lastUpdate: document.querySelector("#last-update"),
  connectionDot: document.querySelector("#connection-dot"),
  connectionLabel: document.querySelector("#connection-label"),
};

const translations = {
  clear: "آرام",
  occupied: "فعال",
  attention: "نیازمند بررسی",
  still: "بی‌حرکت",
  active: "حرکت",
  walking: "راه‌رفتن",
  sitting: "نشستن/بلندشدن",
  intense: "حرکت شدید",
  unknown: "نامشخص",
  occupancy: "حضور",
  motion: "حرکت",
  node: "نود",
  online: "آنلاین",
};

function translate(value) {
  return translations[value] || value;
}

function formatTime(epochSeconds) {
  return new Intl.DateTimeFormat("fa-IR", {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  }).format(new Date(epochSeconds * 1000));
}

function textElement(tag, className, value) {
  const element = document.createElement(tag);
  if (className) {
    element.className = className;
  }
  element.textContent = value;
  return element;
}

function renderRooms(rooms) {
  const cards = rooms.map((room) => {
    const card = document.createElement("article");
    const state = room.online
      ? room.occupied
        ? "occupied"
        : "clear"
      : "offline";
    card.className = `room-card ${state}`;

    const top = document.createElement("div");
    top.className = "room-top";
    const titleGroup = document.createElement("div");
    titleGroup.append(
      textElement("p", "node-id", room.node_id),
      textElement("h3", "", room.room_name),
    );
    const badge = textElement(
      "span",
      `badge ${state}`,
      room.online ? (room.occupied ? "حاضر" : "خالی") : "آفلاین",
    );
    top.append(titleGroup, badge);

    const details = document.createElement("dl");
    const detailRows = [
      ["حرکت", translate(room.motion)],
      [
        "اطمینان",
        room.online ? `${Math.round(room.confidence * 100)}٪` : "—",
      ],
      ["قدرت Wi‑Fi", room.rssi === null ? "—" : `${room.rssi} dBm`],
      [
        "آخرین پیام",
        room.last_seen_seconds === null
          ? "هرگز"
          : `${room.last_seen_seconds.toLocaleString("fa-IR")} ثانیه پیش`,
      ],
    ];
    detailRows.forEach(([label, value]) => {
      const row = document.createElement("div");
      row.append(
        textElement("dt", "", label),
        textElement("dd", "", value),
      );
      details.append(row);
    });

    card.append(top, details);
    return card;
  });

  if (!cards.length) {
    const empty = textElement(
      "p",
      "empty",
      "هنوز اتاقی در config.json تعریف نشده است.",
    );
    elements.rooms.replaceChildren(empty);
  } else {
    elements.rooms.replaceChildren(...cards);
  }
}

function renderEvents(events) {
  const rows = events.map((event) => {
    const row = document.createElement("tr");
    [
      formatTime(event.created_at),
      event.room_name,
      translate(event.event_type),
      translate(event.value),
    ].forEach((value) => row.append(textElement("td", "", value)));
    return row;
  });
  if (!rows.length) {
    const row = document.createElement("tr");
    const cell = textElement("td", "empty-cell", "هنوز رویدادی ثبت نشده است.");
    cell.colSpan = 4;
    row.append(cell);
    elements.events.replaceChildren(row);
  } else {
    elements.events.replaceChildren(...rows);
  }
}

function render(snapshot) {
  elements.buildingName.textContent = snapshot.building_name;
  elements.buildingState.textContent = translate(snapshot.summary.state);
  elements.buildingState.dataset.state = snapshot.summary.state;
  elements.occupied.textContent = snapshot.summary.occupied.toLocaleString("fa-IR");
  elements.online.textContent = `${snapshot.summary.online.toLocaleString("fa-IR")} / ${snapshot.summary.total.toLocaleString("fa-IR")}`;
  elements.offline.textContent = snapshot.summary.offline.toLocaleString("fa-IR");
  elements.lastUpdate.textContent = `آخرین به‌روزرسانی: ${formatTime(snapshot.generated_at)}`;
  renderRooms(snapshot.rooms);
  renderEvents(snapshot.events);
}

async function refresh() {
  try {
    const response = await fetch("/api/v1/snapshot", { cache: "no-store" });
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}`);
    }
    render(await response.json());
    elements.connectionDot.className = "dot online";
    elements.connectionLabel.textContent = "متصل";
  } catch (error) {
    elements.connectionDot.className = "dot offline";
    elements.connectionLabel.textContent = "ارتباط با سرور قطع است";
    console.error(error);
  }
}

refresh();
window.setInterval(refresh, 2000);
