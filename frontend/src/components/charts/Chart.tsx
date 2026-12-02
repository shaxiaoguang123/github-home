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
import { useReducedMotion } from "motion/react";
import { useUI, useResolvedTheme } from "../../lib/store";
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
  const theme = useResolvedTheme();
  const systemReduced = useReducedMotion();
  const reduced = useUI((s) => s.motion) === "low" || !!systemReduced;
  const instance = useRef<ReturnType<typeof echarts.init> | null>(null);
  useEffect(() => {
    if (!ref.current) return;
    const chart = echarts.init(ref.current, undefined, { renderer: "canvas" });
    instance.current = chart;
    const observer = new ResizeObserver(() => {
      const el = ref.current;
      if (
        el &&
        (el.clientWidth !== chart.getWidth() ||
          el.clientHeight !== chart.getHeight())
      )
        chart.resize();
    });
    observer.observe(ref.current);
    return () => {
      observer.disconnect();
      chart.dispose();
      instance.current = null;
    };
  }, []);
  useEffect(() => {
    const text = getComputedStyle(document.documentElement)
      .getPropertyValue("--text-muted")
      .trim();
    instance.current?.setOption(
      {
        color: ["#2f7a63", "#cba76b", "#7b8fbe", "#b77f79"],
        textStyle: { fontFamily: "inherit", color: text },
        animationDuration: 400,
        ...option,
        animation: reduced ? false : (option.animation ?? true),
      },
      { notMerge: true },
    );
  }, [option, theme, reduced]);
  return (
    <div
      ref={ref}
      style={{ height, width: "100%" }}
      role="img"
      aria-label={label}
    />
  );
}
