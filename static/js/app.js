(() => {
  const els = {
    sky: document.getElementById("sky"),
    enableBtn: document.getElementById("enableBtn"),
    placeLabel: document.getElementById("placeLabel"),
    temp: document.getElementById("temp"),
    condition: document.getElementById("condition"),
    feelsLike: document.getElementById("feelsLike"),
    coords: document.getElementById("coords"),
    connStatus: document.getElementById("connStatus"),
    connStatusText: document.getElementById("connStatusText"),
    lastUpdated: document.getElementById("lastUpdated"),
    logList: document.getElementById("logList"),
    logEmpty: document.getElementById("logEmpty"),
    toastStack: document.getElementById("toastStack"),
    humidity: document.getElementById("humidity"),
    wind: document.getElementById("wind"),
    gusts: document.getElementById("gusts"),
    pressure: document.getElementById("pressure"),
    uv: document.getElementById("uv"),
    precipProb: document.getElementById("precipProb"),
  };

  let eventSource = null;

  function setConnStatus(state, label) {
    els.connStatus.classList.remove("live", "error");
    if (state) els.connStatus.classList.add(state);
    els.connStatusText.textContent = label;
  }

  function formatTime(iso) {
    try {
      return new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    } catch {
      return "";
    }
  }

  function round(n, digits = 0) {
    if (n === null || n === undefined || Number.isNaN(n)) return "—";
    return Number(n).toFixed(digits);
  }

  function applySkyTheme(iconKey) {
    const known = ["clear", "cloud", "fog", "drizzle", "rain", "snow", "storm"];
    known.forEach((k) => els.sky.classList.remove(`sky--${k}`));
    if (iconKey) els.sky.classList.add(`sky--${iconKey}`);
  }

  function renderSnapshot(data) {
    els.temp.textContent = round(data.temperature, 0);
    els.condition.textContent = data.condition || "—";
    els.feelsLike.textContent = data.feels_like !== null ? `${round(data.feels_like, 0)}°C` : "—";
    els.humidity.textContent = round(data.humidity, 0);
    els.wind.textContent = round(data.wind_speed, 0);
    els.gusts.textContent = round(data.wind_gusts, 0);
    els.pressure.textContent = round(data.pressure, 0);
    els.uv.textContent = round(data.uv_index, 1);
    els.precipProb.textContent = round(data.precip_probability, 0);
    els.lastUpdated.textContent = `updated ${formatTime(data.fetched_at)}`;
    applySkyTheme(data.icon);
  }

  function addLogEntry({ message, severity = "info", time = new Date().toISOString() }) {
    if (els.logEmpty) {
      els.logEmpty.remove();
      els.logEmpty = null;
    }
    const li = document.createElement("li");
    li.className = `log-item severity-${severity}`;
    li.innerHTML = `
      <span class="log-dot"></span>
      <div>
        <div class="log-time">${formatTime(time)}</div>
        <div>${message}</div>
      </div>
    `;
    els.logList.prepend(li);
    // keep the log from growing forever
    while (els.logList.children.length > 40) {
      els.logList.removeChild(els.logList.lastChild);
    }
  }

  function showToast({ message, severity = "info" }) {
    const toast = document.createElement("div");
    toast.className = `toast severity-${severity}`;
    toast.textContent = message;
    els.toastStack.appendChild(toast);
    setTimeout(() => toast.remove(), 8000);
  }

  function notify(message) {
    if (window.Notification && Notification.permission === "granted") {
      new Notification("Station alert", { body: message, silent: false });
    }
  }

  async function reverseGeocode(lat, lon) {
    try {
      const res = await fetch(
        `https://api.bigdatacloud.net/data/reverse-geocode-client?latitude=${lat}&longitude=${lon}&localityLanguage=en`
      );
      if (!res.ok) throw new Error("reverse geocode failed");
      const data = await res.json();
      const parts = [data.city || data.locality, data.principalSubdivision, data.countryName].filter(Boolean);
      return parts.join(", ") || "Your location";
    } catch {
      return "Your location";
    }
  }

  function startStream(lat, lon) {
    if (eventSource) eventSource.close();
    setConnStatus(null, "connecting…");

    eventSource = new EventSource(`/stream?lat=${lat}&lon=${lon}`);

    eventSource.addEventListener("open", () => setConnStatus("live", "live"));

    eventSource.addEventListener("update", (e) => {
      setConnStatus("live", "live");
      renderSnapshot(JSON.parse(e.data));
    });

    eventSource.addEventListener("alert", (e) => {
      const alert = JSON.parse(e.data);
      addLogEntry({ message: alert.message, severity: alert.severity });
      showToast(alert);
      notify(alert.message);
    });

    eventSource.addEventListener("error", () => {
      setConnStatus("error", "reconnecting…");
    });
  }

  async function beginMonitoring() {
    els.enableBtn.disabled = true;
    els.enableBtn.textContent = "Requesting access…";

    if (window.Notification && Notification.permission === "default") {
      try { await Notification.requestPermission(); } catch { /* ignore */ }
    }

    if (!navigator.geolocation) {
      els.placeLabel.textContent = "Geolocation isn't supported in this browser";
      els.enableBtn.disabled = false;
      els.enableBtn.textContent = "Enable location & alerts";
      return;
    }

    navigator.geolocation.getCurrentPosition(
      async (pos) => {
        const { latitude, longitude } = pos.coords;
        els.coords.textContent = `${latitude.toFixed(3)}, ${longitude.toFixed(3)}`;
        els.enableBtn.textContent = "Monitoring active";

        els.placeLabel.textContent = "Locating…";
        reverseGeocode(latitude, longitude).then((place) => {
          els.placeLabel.textContent = place;
        });

        try {
          const res = await fetch(`/api/weather?lat=${latitude}&lon=${longitude}`);
          const data = await res.json();
          if (!res.ok) throw new Error(data.error || "weather lookup failed");
          renderSnapshot(data);
          addLogEntry({ message: "Monitoring started for your location.", severity: "info" });
        } catch (err) {
          addLogEntry({ message: `Couldn't load weather: ${err.message}`, severity: "warning" });
        }

        startStream(latitude, longitude);
      },
      (err) => {
        els.placeLabel.textContent = "Location access denied";
        els.condition.textContent = "Enable location permissions to monitor live weather.";
        els.enableBtn.disabled = false;
        els.enableBtn.textContent = "Enable location & alerts";
        addLogEntry({ message: `Location error: ${err.message}`, severity: "warning" });
      },
      { enableHighAccuracy: false, timeout: 15000, maximumAge: 60000 }
    );
  }

  els.enableBtn.addEventListener("click", beginMonitoring);
})();