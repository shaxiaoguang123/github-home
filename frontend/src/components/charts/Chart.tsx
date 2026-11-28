import { useEffect, useRef } from "react";
import * as echarts from "echarts/core";
import { BarChart, LineChart, PieChart, HeatmapChart } from "echarts/charts";
import {
  GridComponent,
  TooltipComponent,
  LegendComponent,
  CalendarComponent,
  VisualMapComponent,
} from "echarts/components";
import { CanvasRenderer } from "echarts/renderers";
import { useUI } from "../../lib/store";
echarts.use([
  BarChart,
  LineChart,
  PieChart,
  HeatmapChart,
  GridComponent,
  TooltipComponent,
  LegendComponent,
  CalendarComponent,
  VisualMapComponent,
  CanvasRenderer,
]);
export default function Chart({
  option,
  height = 280,
  label = "学习统计图表",
}: {
  option: any;
  height?: number;
  label?: string;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const theme = useUI((s) => s.theme);
  useEffect(() => {
    if (!ref.current) return;
    const chart = echarts.init(ref.current, undefined, { renderer: "canvas" });
    const text = getComputedStyle(document.documentElement)
      .getPropertyValue("--text-muted")
      .trim();
    const reduced =
      window.matchMedia("(prefers-reduced-motion: reduce)").matches ||
      useUI.getState().motion === "low";
    chart.setOption({
      color: ["#2f7a63", "#cba76b", "#7b8fbe", "#b77f79"],
      textStyle: { fontFamily: "inherit", color: text },
      animation: !reduced,
      animationDuration: 400,
      ...option,
    });
    const observer = new ResizeObserver(() => chart.resize());
    observer.observe(ref.current);
    return () => {
      observer.disconnect();
      chart.dispose();
    };
  }, [option, theme]);
  return (
    <div
      ref={ref}
      style={{ height, width: "100%" }}
      role="img"
      aria-label={label}
    />
  );
}
