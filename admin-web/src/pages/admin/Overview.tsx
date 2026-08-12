import { useCallback, useEffect, useMemo, useState } from "react";
import { Card, Grid, Input, Progress, Table, Typography } from "antd";
import type { ColumnsType } from "antd/es/table";
import {
  MessageOutlined,
  RobotOutlined,
  SearchOutlined,
  TeamOutlined,
  ThunderboltOutlined,
} from "@ant-design/icons";
import { api } from "../../api/client";
import type {
  AdminDashboard,
  BotUsageRow,
  Overview as OverviewData,
} from "../../api/types";
import { toast } from "../../lib/toast";
import { nfmt } from "../../lib/format";
import { EmptyState, ErrorState, PageSkeleton } from "../../components/StateViews";
import { CompactPager, usePagedData } from "../../components/CompactPager";

function averageTokens(tokens: number, chats: number) {
  return chats ? Math.round(tokens / chats) : 0;
}

function formatMoney(value?: number | null, prefix = "", suffix = "") {
  return value == null ? "Chưa có dữ liệu" : `${prefix}${nfmt(value)}${suffix}`;
}


export default function Overview() {
  const screens = Grid.useBreakpoint();
  const isMobile = screens.md === false;
  const [data, setData] = useState<OverviewData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState("");

  const [dash, setDash] = useState<AdminDashboard | null>(null);
  const [dashLoading, setDashLoading] = useState(true);
  const [dashError, setDashError] = useState<string | null>(null);

  const load = useCallback(() => {
    setLoading(true);
    setError(null);
    api<OverviewData>("GET", "/monitoring/overview")
      .then(setData)
      .catch((caught) => {
        const message = (caught as Error).message;
        setError(message);
        toast.error(message);
      })
      .finally(() => setLoading(false));
  }, []);

  const loadDash = useCallback(() => {
    setDashLoading(true);
    setDashError(null);
    api<AdminDashboard>("GET", "/monitoring/dashboard")
      .then(setDash)
      .catch((caught) => {
        const message = (caught as Error).message;
        setDashError(message);
        toast.error(message);
      })
      .finally(() => setDashLoading(false));
  }, []);

  useEffect(() => {
    load();
    loadDash();
  }, [load, loadDash]);

  const rankedBots = useMemo(
    () => [...(data?.bots || [])].sort((left, right) => right.total_tokens - left.total_tokens),
    [data?.bots],
  );

  const filteredBots = useMemo(() => {
    const keyword = search.trim().toLocaleLowerCase("vi");
    if (!keyword) return rankedBots;
    return rankedBots.filter((bot) =>
      (bot.bot_name || bot.bot_id).toLocaleLowerCase("vi").includes(keyword),
    );
  }, [rankedBots, search]);

  const { pageData, pager } = usePagedData(filteredBots, 8);

  const totalTokens = data?.total_tokens || 0;
  const topBots = rankedBots.slice(0, 5);

  const columns: ColumnsType<BotUsageRow> = [
    {
      title: "Hạng",
      width: 62,
      render: (_, bot) => {
        const rank = rankedBots.findIndex((item) => item.bot_id === bot.bot_id) + 1;
        return <span className={`t3-rank-badge rank-${rank}`}>{rank}</span>;
      },
    },
    {
      title: "Bot",
      dataIndex: "bot_name",
      sorter: (left, right) =>
        (left.bot_name || left.bot_id).localeCompare(right.bot_name || right.bot_id, "vi"),
      render: (_, bot) => (
        <div className="t3-overview-bot">
          <span className="t3-bot-icon">
            <RobotOutlined />
          </span>
          <div>
            <Typography.Text strong>{bot.bot_name || "Bot chưa đặt tên"}</Typography.Text>
          </div>
        </div>
      ),
    },
    {
      title: "Token",
      dataIndex: "total_tokens",
      width: 150,
      sorter: (left, right) => left.total_tokens - right.total_tokens,
      defaultSortOrder: "descend",
      render: (tokens: number) => {
        const percent = totalTokens ? Math.round((tokens / totalTokens) * 100) : 0;
        return (
          <div className="t3-overview-usage-cell">
            <div>
              <Typography.Text strong>{nfmt(tokens)}</Typography.Text>
              <span>{percent}%</span>
            </div>
            <Progress percent={percent} showInfo={false} size="small" strokeColor="var(--color-primary)" />
          </div>
        );
      },
    },
    {
      title: "Lượt chat",
      dataIndex: "chat_count",
      width: 112,
      sorter: (left, right) => left.chat_count - right.chat_count,
      render: (value: number) => nfmt(value),
    },
    {
      title: "Token / lượt",
      width: 116,
      sorter: (left, right) =>
        averageTokens(left.total_tokens, left.chat_count) -
        averageTokens(right.total_tokens, right.chat_count),
      render: (_, bot) => nfmt(averageTokens(bot.total_tokens, bot.chat_count)),
    },
    {
      title: "Chi phí AI",
      dataIndex: "dify_cost",
      width: 112,
      sorter: (left, right) => (left.dify_cost || 0) - (right.dify_cost || 0),
      render: (value?: number | null) => formatMoney(value, "$"),
    },
  ];

  const kpi = dash?.overview;
  const kpiCards = [
    {
      key: "customers",
      label: "TỔNG KHÁCH HÀNG",
      value: nfmt(kpi?.total_customers),
      icon: <TeamOutlined />,
      tone: "is-blue",
    },
    {
      key: "bots",
      label: "TỔNG CHATBOT",
      value: nfmt(kpi?.total_bots),
      icon: <RobotOutlined />,
      tone: "is-violet",
    },
    {
      key: "conversations",
      label: "TỔNG HỘI THOẠI",
      value: nfmt(kpi?.total_conversations),
      icon: <MessageOutlined />,
      tone: "is-amber",
    },
    {
      key: "tokens",
      label: "TỔNG TOKEN",
      value: nfmt(kpi?.total_tokens),
      icon: <ThunderboltOutlined />,
      tone: "is-red",
    },
  ];

  const overviewTab = (
    <>
      {dashError ? (
        <ErrorState subTitle={dashError} onRetry={loadDash} />
      ) : dashLoading && !dash ? (
        <div className="t3-dash-kpi-grid">
          <PageSkeleton rows={2} />
        </div>
      ) : (
        <section className="t3-dash-kpi-grid" aria-label="Chỉ số tổng quan">
          {kpiCards.map((card) => (
            <Card key={card.key} className={`t3-kpi-card ${card.tone}`}>
              <div className="t3-kpi-top">
                <Typography.Text type="secondary">{card.label}</Typography.Text>
                <span className={`t3-kpi-icon ${card.tone}`}>{card.icon}</span>
              </div>
              <div className="t3-kpi-value">{card.value}</div>
            </Card>
          ))}
        </section>
      )}

      {error ? (
        <ErrorState subTitle={error} onRetry={load} />
      ) : loading && !data ? (
        <PageSkeleton rows={6} />
      ) : (
        <div className="t3-overview-grid">
          <Card className="t3-overview-table-card">
            <div className="t3-panel-heading">
              <div>
                <Typography.Title level={4}>Xếp hạng bot theo token</Typography.Title>
              </div>
              {!isMobile && (
                <Input
                  allowClear
                  className="t3-overview-search"
                  prefix={<SearchOutlined />}
                  placeholder="Tìm theo tên bot..."
                  value={search}
                  onChange={(event) => setSearch(event.target.value)}
                />
              )}
            </div>

            {isMobile && (
              <div className="t3-mobile-overview-search">
                <Input
                  allowClear
                  prefix={<SearchOutlined />}
                  placeholder="Tìm theo tên bot..."
                  value={search}
                  onChange={(event) => setSearch(event.target.value)}
                />
              </div>
            )}

            {!isMobile ? (
              <>
                <Table
                  rowKey="bot_id"
                  loading={loading}
                  dataSource={pageData}
                  columns={columns}
                  size="middle"
                  pagination={false}
                  locale={{
                    emptyText: <EmptyState description="Chưa có dữ liệu sử dụng trong tháng này." />,
                  }}
                />
                <CompactPager {...pager} />
              </>
            ) : (
              <div className="t3-overview-mobile-list">
                {filteredBots.length ? (
                  filteredBots.map((bot) => {
                    const rank = rankedBots.findIndex((item) => item.bot_id === bot.bot_id) + 1;
                    const percent = totalTokens ? Math.round((bot.total_tokens / totalTokens) * 100) : 0;
                    return (
                      <article className="t3-overview-mobile-card" key={bot.bot_id}>
                        <div className="t3-overview-mobile-head">
                          <span className={`t3-rank-badge rank-${rank}`}>{rank}</span>
                          <div>
                            <Typography.Text strong>{bot.bot_name || "Bot chưa đặt tên"}</Typography.Text>
                            <Typography.Text type="secondary">
                              {nfmt(bot.chat_count)} lượt chat
                            </Typography.Text>
                          </div>
                          <strong>{nfmt(bot.total_tokens)}</strong>
                        </div>
                        <Progress percent={percent} size="small" strokeColor="var(--color-primary)" />
                        <div className="t3-overview-mobile-meta">
                          <span>{percent}% tổng token</span>
                          <span>{nfmt(averageTokens(bot.total_tokens, bot.chat_count))} token/lượt</span>
                        </div>
                      </article>
                    );
                  })
                ) : (
                  <EmptyState description="Không tìm thấy bot phù hợp." />
                )}
              </div>
            )}
          </Card>

          <aside className="t3-overview-side">
            <Card className="t3-overview-summary-card">
              <div className="t3-panel-title-row">
                <Typography.Title level={4}>Phân bổ sử dụng</Typography.Title>
                <Typography.Text type="secondary">{data?.period}</Typography.Text>
              </div>

              {topBots.length && totalTokens ? (
                <div className="t3-distribution-list">
                  {topBots.map((bot) => {
                    const percent = Math.round((bot.total_tokens / totalTokens) * 100);
                    return (
                      <div className="t3-distribution-row" key={bot.bot_id}>
                        <div className="t3-distribution-copy">
                          <Typography.Text ellipsis>{bot.bot_name || bot.bot_id}</Typography.Text>
                          <span>{percent}%</span>
                        </div>
                        <Progress percent={percent} showInfo={false} size="small" strokeColor="var(--color-primary)" />
                      </div>
                    );
                  })}
                </div>
              ) : (
                <EmptyState description="Chưa có dữ liệu token." />
              )}
            </Card>

          </aside>
        </div>
      )}
    </>
  );

  return (
    <div className="t3-overview-page">{overviewTab}</div>
  );
}
