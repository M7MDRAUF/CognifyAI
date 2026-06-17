"use client";

import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { QualityPoint } from "@/lib/types/evaluation";

export function QualityLineChart({ points }: { points: QualityPoint[] }) {
  const data = points.map((point, index) => ({
    index: index + 1,
    quality: Number((point.answer_quality * 100).toFixed(1)),
  }));
  const average =
    data.length === 0
      ? 0
      : Math.round(data.reduce((sum, point) => sum + point.quality, 0) / data.length);

  return (
    <Card>
      <CardHeader>
        <CardTitle>Answer quality over time</CardTitle>
      </CardHeader>
      <CardContent>
        <p className="sr-only">
          Answer relevance across {data.length} queries, averaging {average}%.
        </p>
        {data.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            No quality data yet. Run a query from the Chat tab to see answer quality trend over
            time.
          </p>
        ) : (
          <ResponsiveContainer width="100%" height={220}>
            <LineChart data={data}>
              <CartesianGrid strokeDasharray="3 3" />
              <XAxis dataKey="index" />
              <YAxis domain={[0, 100]} />
              <Tooltip />
              <Line type="monotone" dataKey="quality" stroke="var(--chart-1)" />
            </LineChart>
          </ResponsiveContainer>
        )}
      </CardContent>
    </Card>
  );
}
