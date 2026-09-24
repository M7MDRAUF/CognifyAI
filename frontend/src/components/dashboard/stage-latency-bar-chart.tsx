"use client";

import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { AGENT_LABELS } from "@/components/chat/agent-runs-panel";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { StageLatency } from "@/lib/types/evaluation";
import { agentNameSchema } from "@/lib/types/query";
import { formatLatency } from "@/lib/utils/format";

function stageLabel(agentName: string): string {
  const parsed = agentNameSchema.safeParse(agentName);
  return parsed.success ? AGENT_LABELS[parsed.data] : agentName;
}

export function StageLatencyBarChart({ stages }: { stages: StageLatency[] }) {
  // Named stages in seconds; every label shown, none skipped at laptop width (FE-039).
  const data = stages.map((stage) => ({
    agent: stageLabel(stage.agent_name),
    seconds: Number((stage.average_latency_ms / 1000).toFixed(1)),
    text: formatLatency(stage.average_latency_ms),
  }));

  return (
    <Card>
      <CardHeader>
        <CardTitle>Agent latency by stage</CardTitle>
      </CardHeader>
      <CardContent>
        <p className="sr-only">
          {data.map((stage) => `${stage.agent}: ${stage.text}`).join("; ") ||
            "No agent latency recorded."}
        </p>
        {data.length === 0 ? (
          <p className="text-sm text-muted-foreground">No agent activity yet.</p>
        ) : (
          <ResponsiveContainer width="100%" height={220}>
            <BarChart data={data}>
              <CartesianGrid strokeDasharray="3 3" />
              <XAxis dataKey="agent" interval={0} tick={{ fontSize: 11 }} />
              <YAxis unit=" s" />
              <Tooltip />
              <Bar dataKey="seconds" name="Average latency (s)" fill="var(--chart-2)" />
            </BarChart>
          </ResponsiveContainer>
        )}
      </CardContent>
    </Card>
  );
}
