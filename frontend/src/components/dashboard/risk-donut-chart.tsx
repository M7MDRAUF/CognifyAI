"use client";

import { Pie, PieChart, ResponsiveContainer, Tooltip } from "recharts";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { RiskCategoryCount } from "@/lib/types/evaluation";

const COLORS = [
  "var(--chart-1)",
  "var(--chart-2)",
  "var(--chart-3)",
  "var(--chart-4)",
  "var(--chart-5)",
];

export function RiskDonutChart({ categories }: { categories: RiskCategoryCount[] }) {
  const data = categories.map((category, index) => ({
    name: category.category,
    value: category.count,
    fill: COLORS[index % COLORS.length],
  }));

  return (
    <Card>
      <CardHeader>
        <CardTitle>Risk categories</CardTitle>
      </CardHeader>
      <CardContent>
        <p className="sr-only">
          {data.map((slice) => `${slice.name}: ${String(slice.value)}`).join("; ") ||
            "No risks identified."}
        </p>
        {data.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            No risk data yet. Risk categories (ethical, privacy, operational, and others) appear
            here after queries complete.
          </p>
        ) : (
          <ResponsiveContainer width="100%" height={220}>
            <PieChart>
              <Pie data={data} dataKey="value" nameKey="name" innerRadius={50} outerRadius={80} />
              <Tooltip />
            </PieChart>
          </ResponsiveContainer>
        )}
      </CardContent>
    </Card>
  );
}
