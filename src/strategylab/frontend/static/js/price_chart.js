import { format_display_date } from "./period_selection.js";

const CHART_COLOUR = "#86c90f";
const CHART_BACKGROUND = "#151815";
const CHART_TEXT = "#f2f4f2";
const CHART_GRID = "#282d28";
const STRATEGY_COLOURS = { A: "#86c90f", B: "#38bdf8" };

let resize_observer = null;

export function render_price_chart(element, records, saved_viewport = null, on_viewport_change = () => {}, purchase_marker = null) {
  const dates = records.map((record) => record.date);
  const closes = records.map((record) => record.close);
  const base = Math.min(...closes) * 0.97;
  const x_range = saved_viewport?.xaxis_range;
  const y_range = saved_viewport?.yaxis_range;
  const data = [
    {
      x: dates,
      y: closes.map(() => base),
      type: "scatter",
      mode: "lines",
      line: { color: "rgba(134,201,15,0)", width: 0 },
      hoverinfo: "skip",
      showlegend: false,
    },
    {
      x: dates,
      y: closes,
      type: "scatter",
      mode: "lines",
      line: { color: CHART_COLOUR, width: 2 },
      fill: "tonexty",
      fillcolor: "rgba(134,201,15,0.14)",
      hovertemplate: "%{x|%d/%m/%Y}<br>Closing price: £%{y:.4f}<extra></extra>",
      name: "Closing price (GBP)",
      showlegend: false,
    },
  ];
  const marker_groups = Array.isArray(purchase_marker) ? purchase_marker : purchase_marker ? [{ role: "A", transactions: [purchase_marker], visible: true }] : [];
  for (const group of marker_groups) {
    for (const action of ["buy", "sell"]) {
      const transactions = (group.transactions || []).filter((item) => item.action === action);
      if (!transactions.length) continue;
      data.push({
        x: transactions.map((item) => item.execution_date),
        y: transactions.map((item) => item.execution_price),
        type: "scatter", mode: "markers+text",
        marker: { color: STRATEGY_COLOURS[group.role] || STRATEGY_COLOURS.A, size: 13, symbol: action === "buy" ? "triangle-up" : "triangle-down", line: { color: CHART_BACKGROUND, width: 1 } },
        text: transactions.map(() => `${group.role} ${action === "buy" ? "Buy" : "Sell"}`),
        textposition: action === "buy" ? "top center" : "bottom center",
        name: `Strategy ${group.role} — ${action === "buy" ? "Buy" : "Sell"}`,
        hovertemplate: "%{x|%d/%m/%Y}<br>%{text}<br>Quantity: %{customdata[0]}<br>Opening execution price: £%{y:.6f}<br>Transaction value: £%{customdata[1]:.2f}<br>Fee: £%{customdata[2]:.2f}<br>Decision date: %{customdata[3]}<extra></extra>",
        customdata: transactions.map((item) => {
          const quantity = Number(item.quantity).toFixed(8).replace(/0+$/, "").replace(/\.$/, "");
          return [Number(item.quantity) > 0 && Number(quantity) === 0 ? "< 0.000000005" : quantity, item.transaction_value, item.fee, item.decision_date ? format_display_date(item.decision_date) : "Initial state"];
        }),
        showlegend: true,
        visible: group.visible === false ? "legendonly" : true,
      });
    }
  }
  const layout = {
    autosize: true,
    paper_bgcolor: CHART_BACKGROUND,
    plot_bgcolor: CHART_BACKGROUND,
    font: { family: '"Segoe UI", Arial, sans-serif', color: CHART_TEXT },
    legend: { font: { color: CHART_TEXT } },
    margin: { l: 66, r: 24, t: 28, b: 58 },
    hovermode: "x unified",
    uirevision: "iitu-2020-2024-v1",
    xaxis: {
      type: "date",
      tickformat: "%d/%m/%Y",
      title: { text: "Trading date" },
      gridcolor: CHART_GRID,
      linecolor: CHART_GRID,
      rangeslider: { visible: false },
      ...(x_range ? { range: x_range, autorange: false } : {}),
    },
    yaxis: {
      title: { text: "Closing price (GBP)" },
      tickprefix: "£",
      tickformat: ".2f",
      gridcolor: CHART_GRID,
      linecolor: CHART_GRID,
      zeroline: false,
      ...(y_range ? { range: y_range, autorange: false } : {}),
    },
  };
  const config = {
    responsive: true,
    scrollZoom: true,
    displaylogo: false,
    modeBarButtonsToRemove: ["select2d", "lasso2d", "autoScale2d", "sendChartToCloud"],
    toImageButtonOptions: { format: "png", filename: "iitu-closing-price" },
  };

  return window.Plotly.react(element, data, layout, config).then(() => {
    element.removeAllListeners?.("plotly_relayout");
    element.on("plotly_relayout", (update) => {
      if (update["xaxis.autorange"] || update["yaxis.autorange"]) {
        on_viewport_change(null);
        return;
      }
      const viewport = {};
      const x0 = update["xaxis.range[0]"] ?? update["xaxis.range"]?.[0];
      const x1 = update["xaxis.range[1]"] ?? update["xaxis.range"]?.[1];
      const y0 = update["yaxis.range[0]"] ?? update["yaxis.range"]?.[0];
      const y1 = update["yaxis.range[1]"] ?? update["yaxis.range"]?.[1];
      if (x0 !== undefined && x1 !== undefined) viewport.xaxis_range = [x0, x1];
      if (y0 !== undefined && y1 !== undefined) viewport.yaxis_range = [y0, y1];
      if (Object.keys(viewport).length) on_viewport_change(viewport);
    });
    if (!resize_observer) {
      resize_observer = new ResizeObserver(() => window.Plotly.Plots.resize(element));
      resize_observer.observe(element);
    } else {
      resize_observer.disconnect();
      resize_observer.observe(element);
    }
  });
}

export function reset_chart_view(element) {
  return window.Plotly.relayout(element, { "xaxis.autorange": true, "yaxis.autorange": true });
}
