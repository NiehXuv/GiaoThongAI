const PERIODS = ["Cao điểm sáng", "Cao điểm trưa", "Cao điểm chiều", "Giờ thường"];
const TRAFFIC_COLORS = {
  "Thông thoáng": "#39cb8b",
  "Chậm": "#f3c94f",
  "Ùn tắc": "#f39b45",
  "Ùn tắc nặng": "#f16d69",
  "Không đủ dữ liệu": "#718096",
  "Chưa có ảnh": "#556171"
};
const COLOR_FIELDS = [
  ["green_percent", "Xanh"],
  ["yellow_percent", "Vàng"],
  ["orange_percent", "Cam"],
  ["red_percent", "Đỏ"]
];
let dashboardData = null;
let refreshTimer = null;

const $ = (selector) => document.querySelector(selector);
const number = (value) => {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : null;
};
const escapeHtml = (value) =>
  String(value).replace(/[&<>"']/g, (char) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;"
  })[char]);
const formatNumber = (value, digits = 2) =>
  value == null ? "—" : Number(value).toFixed(digits);

function setOptions(select, values, firstLabel) {
  const previous = select.value;
  select.replaceChildren(new Option(firstLabel, ""));
  for (const value of values) select.add(new Option(value, value));
  if ([...select.options].some((option) => option.value === previous)) {
    select.value = previous;
  }
}

function populateFilters(data) {
  setOptions($("#date-filter"), [...new Set(data.details.map((row) => row.date))].sort(), "Tất cả ngày");
  setOptions($("#period-filter"), PERIODS, "Tất cả khung giờ");
  setOptions($("#segment-filter"), Object.keys(data.regions).sort(), "Tất cả đoạn");
}

function filteredRows() {
  if (!dashboardData) return [];
  const date = $("#date-filter").value;
  const period = $("#period-filter").value;
  const segment = $("#segment-filter").value;
  return dashboardData.details.filter((row) =>
    (!date || row.date === date) &&
    (!period || row.period === period) &&
    (!segment || row.segment === segment)
  );
}

function uniqueCaptureCount(rows) {
  return new Set(rows.map((row) => row.image)).size;
}

function updateKpis(rows) {
  const usable = rows.map((row) => number(row.mean_congestion_score)).filter((v) => v != null);
  const coverage = rows.map((row) => number(row.color_coverage_percent)).filter((v) => v != null);
  const average = usable.length ? usable.reduce((a, b) => a + b, 0) / usable.length : null;
  const averageCoverage = coverage.length ? coverage.reduce((a, b) => a + b, 0) / coverage.length : null;
  $("#kpi-captures").textContent = String(uniqueCaptureCount(rows));
  $("#kpi-capture-note").textContent = `${rows.length} kết quả đoạn/ảnh`;
  $("#kpi-segments").textContent = String(new Set(rows.map((row) => row.segment)).size);
  $("#kpi-score").textContent = formatNumber(average, 2);
  $("#kpi-score-label").textContent = average == null ? "Chưa có dữ liệu màu" : trafficLabel(average);
  $("#kpi-coverage").textContent = averageCoverage == null ? "—" : `${averageCoverage.toFixed(1)}%`;
}

function trafficLabel(score) {
  if (score < 1.5) return "Thông thoáng";
  if (score < 2.5) return "Chậm";
  if (score < 3.5) return "Ùn tắc";
  return "Ùn tắc nặng";
}

function renderTrend(rows) {
  const selectedSegment = $("#segment-filter").value;
  const segments = selectedSegment
    ? [selectedSegment]
    : [...new Set(rows.map((row) => row.segment))].sort();
  const series = segments.map((segment) => ({
    segment,
    rows: rows.filter((row) => row.segment === segment)
      .filter((row) => number(row.mean_congestion_score) != null)
      .sort((a, b) => a.captured_at_local.localeCompare(b.captured_at_local))
  })).filter((item) => item.rows.length);
  const container = $("#trend-chart");
  if (!series.length) {
    container.innerHTML = '<div class="empty-state">Không có điểm màu trong bộ lọc này.</div>';
    return;
  }
  const width = Math.max(container.clientWidth, 480);
  const height = 225;
  const pad = { left: 36, right: 12, top: 14, bottom: 30 };
  const innerW = width - pad.left - pad.right;
  const innerH = height - pad.top - pad.bottom;
  const xFor = (index, count) => pad.left + (count <= 1 ? innerW / 2 : index * innerW / (count - 1));
  const yFor = (score) => pad.top + (4 - score) * innerH / 3;
  const grid = [1, 2, 3, 4].map((score) => {
    const y = yFor(score);
    return `<line x1="${pad.left}" y1="${y}" x2="${width - pad.right}" y2="${y}" stroke="#273443" stroke-dasharray="3 5"/><text x="${pad.left - 10}" y="${y + 3}" fill="#8290a0" text-anchor="end" font-size="9">${score}</text>`;
  }).join("");
  const colors = ["#45d6cb", "#87a8ff", "#f3c94f", "#ff8b5c", "#d084ff", "#f16d69"];
  const lines = series.map(({ segment, rows: points }, seriesIndex) => {
    const color = colors[seriesIndex % colors.length];
    const coords = points.map((row, index) => [xFor(index, points.length), yFor(Number(row.mean_congestion_score))]);
    const polyline = coords.map(([x, y]) => `${x},${y}`).join(" ");
    const circles = coords.map(([x, y], index) =>
      `<circle cx="${x}" cy="${y}" r="3" fill="${color}"><title>${escapeHtml(segment)} · ${escapeHtml(points[index].captured_at_local)} · ${points[index].mean_congestion_score}</title></circle>`
    ).join("");
    const label = series.length <= 4
      ? `<text x="${width - pad.right - 2}" y="${pad.top + 13 + seriesIndex * 12}" text-anchor="end" fill="${color}" font-size="9">${escapeHtml(segment)}</text>`
      : "";
    return `<polyline points="${polyline}" fill="none" stroke="${color}" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round"/>${circles}${label}`;
  }).join("");
  const labels = series[0].rows.filter((_, index) =>
    index === 0 || index === series[0].rows.length - 1 || index % Math.ceil(series[0].rows.length / 5) === 0
  ).map((row) => {
    const index = series[0].rows.indexOf(row);
    const time = row.time?.slice(0, 5) || "";
    return `<text x="${xFor(index, series[0].rows.length)}" y="${height - 7}" fill="#8290a0" text-anchor="middle" font-size="9">${escapeHtml(time)}</text>`;
  }).join("");
  container.innerHTML = `<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="Điểm ùn tắc theo thời gian">${grid}${lines}${labels}</svg>`;
}

function renderMap(data) {
  const preview = $("#map-preview");
  if (!data.latestImage || !data.referenceImageSize) {
    preview.innerHTML = '<div class="empty-state">Không có ảnh tham chiếu để hiển thị.</div>';
    $("#latest-capture").textContent = "Chưa có ảnh";
    return;
  }
  const [width, height] = data.referenceImageSize;
  const entries = Object.entries(data.regions);
  const colors = ["#f3c94f", "#39cb8b", "#73adff", "#f39b45", "#d084ff", "#f16d69"];
  const polygons = entries.map(([name, points], index) => {
    const coords = points.map((point) => point.map(Number).join(",")).join(" ");
    const color = colors[index % colors.length];
    const center = points.reduce((sum, point) => [sum[0] + Number(point[0]) / 4, sum[1] + Number(point[1]) / 4], [0, 0]);
    return `<polygon points="${coords}" fill="${color}" fill-opacity=".12" stroke="${color}" stroke-width="2"/><text x="${center[0]}" y="${center[1]}" fill="white" stroke="#111820" stroke-width="3" paint-order="stroke" text-anchor="middle" font-size="16">${escapeHtml(name)}</text>`;
  }).join("");
  preview.innerHTML = `<img src="/api/latest-image?v=${encodeURIComponent(data.latestTimestamp)}" alt="Ảnh giao thông mới nhất"><svg viewBox="0 0 ${width} ${height}" preserveAspectRatio="xMidYMid meet" aria-label="Các đoạn đường đã đánh dấu">${polygons}</svg>`;
  $("#latest-capture").textContent = data.latestTimestamp
    ? `Ảnh mới nhất · ${data.latestTimestamp.replace("T", " ").slice(0, 19)}`
    : "Ảnh mới nhất";
}

function renderHeatmap(rows) {
  const segments = [...new Set(rows.map((row) => row.segment))].sort();
  const body = $("#period-table tbody");
  if (!segments.length) {
    body.innerHTML = '<tr><td colspan="6" class="empty-cell">Không có dữ liệu theo bộ lọc.</td></tr>';
    return;
  }
  const output = segments.map((segment) => {
    const selected = rows.filter((row) => row.segment === segment);
    const cells = PERIODS.map((period) => {
      const periodRows = selected.filter((row) => row.period === period);
      const scores = periodRows.map((row) => number(row.mean_congestion_score)).filter((v) => v != null);
      const average = scores.length ? scores.reduce((a, b) => a + b, 0) / scores.length : null;
      const label = average == null ? (periodRows.length ? "Không đủ dữ liệu" : "Chưa có ảnh") : trafficLabel(average);
      const color = TRAFFIC_COLORS[label];
      const text = average == null ? label : `${average.toFixed(2)} · ${label}`;
      return `<td><span class="heat-cell" style="color:${color};background:${color}18">${escapeHtml(text)}</span></td>`;
    }).join("");
    return `<tr><td>${escapeHtml(segment)}</td>${cells}<td>${uniqueCaptureCount(selected)}</td></tr>`;
  }).join("");
  body.innerHTML = output;
}

function renderDetails(rows) {
  const body = $("#detail-table tbody");
  $("#detail-count").textContent = `${rows.length} bản ghi`;
  if (!rows.length) {
    body.innerHTML = '<tr><td colspan="10" class="empty-cell">Không có dữ liệu theo bộ lọc.</td></tr>';
    return;
  }
  const sorted = [...rows].sort((a, b) =>
    b.captured_at_local.localeCompare(a.captured_at_local) || a.segment.localeCompare(b.segment)
  );
  body.innerHTML = sorted.slice(0, 500).map((row) => {
    const color = TRAFFIC_COLORS[row.traffic_level] || "#718096";
    const coverage = number(row.color_coverage_percent) ?? 0;
    return `<tr>
      <td>${escapeHtml(row.captured_at_local.replace("T", " ").slice(0, 19))}</td>
      <td>${escapeHtml(row.segment)}</td>
      <td>${escapeHtml(row.period)}</td>
      <td><span class="traffic-badge" style="color:${color}">${escapeHtml(row.traffic_level)}</span></td>
      <td>${formatNumber(number(row.mean_congestion_score), 3)}</td>
      <td><span class="coverage-bar"><i style="width:${Math.max(0, Math.min(100, coverage))}%"></i></span>${coverage.toFixed(1)}%</td>
      ${COLOR_FIELDS.map(([key]) => `<td>${formatNumber(number(row[key]), 1)}%</td>`).join("")}
    </tr>`;
  }).join("");
  if (sorted.length > 500) {
    body.insertAdjacentHTML("beforeend", `<tr><td colspan="10" class="empty-cell">Đang hiển thị 500 / ${sorted.length} dòng; hãy lọc theo ngày hoặc đoạn.</td></tr>`);
  }
}

function render() {
  const rows = filteredRows();
  updateKpis(rows);
  renderTrend(rows);
  renderHeatmap(rows);
  renderDetails(rows);
}

async function loadData() {
  const status = $("#update-status");
  try {
    const response = await fetch("/api/data", { cache: "no-store" });
    if (!response.ok) throw new Error(`Máy chủ trả về ${response.status}`);
    const data = await response.json();
    const oldFilters = {
      date: $("#date-filter").value,
      period: $("#period-filter").value,
      segment: $("#segment-filter").value
    };
    dashboardData = data;
    populateFilters(data);
    $("#date-filter").value = oldFilters.date;
    $("#period-filter").value = oldFilters.period;
    $("#segment-filter").value = oldFilters.segment;
    renderMap(data);
    render();
    status.textContent = `Đã cập nhật ${new Date().toLocaleTimeString("vi-VN")}`;
  } catch (error) {
    status.textContent = `Lỗi tải dữ liệu: ${error.message}`;
  }
}

for (const selector of ["#date-filter", "#period-filter", "#segment-filter"]) {
  $(selector).addEventListener("change", render);
}
$("#refresh-button").addEventListener("click", loadData);
window.addEventListener("resize", () => dashboardData && render());
loadData();
refreshTimer = window.setInterval(loadData, 10000);
