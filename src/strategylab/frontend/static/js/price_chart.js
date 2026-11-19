const CHART_COLOUR = "#5f9cf7";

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
      line: { color: "rgba(95,156,247,0)", width: 0 },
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
      fillcolor: "rgba(95,156,247,0.14)",
      hovertemplate: "%{x|%d %b %Y}<br>Closing price: £%{y:.4f}<extra></extra>",
      name: "Closing price (GBP)",
      showlegend: false,
    },
  ];
  if (purchase_marker) {
    const quantity_display = Number(purchase_marker.quantity).toFixed(8).replace(/0+$/, "").replace(/\.$/, "");
    const displayed_quantity = Number(purchase_marker.quantity) > 0 && Number(quantity_display) === 0 ? "< 0.000000005" : quantity_display;
    data.push({
      x: [purchase_marker.execution_date],
      y: [purchase_marker.execution_price],
      type: "scatter",
      mode: "markers",
      marker: { color: "#55d28a", size: 13, symbol: "triangle-up", line: { color: "#102418", width: 1 } },
      name: "Buy",
      hovertemplate: "%{x|%d %b %Y}<br>Buy<br>Quantity: %{customdata[0]}<br>Opening price: £%{y:.6f}<br>Transaction value: £%{customdata[1]:.2f}<br>Fee: £%{customdata[2]:.2f}<extra></extra>",
      customdata: [[displayed_quantity, purchase_marker.transaction_value, purchase_marker.fee]],
      showlegend: true,
    });
  }
  const layout = {
    autosize: true,
    paper_bgcolor: "#141b16",
    plot_bgcolor: "#141b16",
    font: { family: '"Segoe UI", Arial, sans-serif', color: "#dce7df" },
    margin: { l: 66, r: 24, t: 28, b: 58 },
    hovermode: "x unified",
    uirevision: "iitu-2020-2024-v1",
    xaxis: {
      type: "date",
      title: { text: "Trading date" },
      gridcolor: "#29362e",
      linecolor: "#45564b",
      rangeslider: { visible: false },
      ...(x_range ? { range: x_range, autorange: false } : {}),
    },
    yaxis: {
      title: { text: "Closing price (GBP)" },
      tickprefix: "£",
      tickformat: ".2f",
      gridcolor: "#29362e",
      linecolor: "#45564b",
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
