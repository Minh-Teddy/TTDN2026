export const queryKeys = {
  botProvision: (botId: string | null | undefined) => ["bot", botId, "provision"] as const,
  botKnowledge: (botId: string | null | undefined) => ["bot", botId, "knowledge"] as const,
};
