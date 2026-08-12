import { useCallback, useEffect, useMemo, useState } from "react";
import { Button, Card, Empty, Input, Space, Table, Tag, Typography } from "antd";
import type { ColumnsType } from "antd/es/table";
import { EyeOutlined, MessageOutlined, PlusOutlined, RobotOutlined, SearchOutlined, ThunderboltOutlined } from "@ant-design/icons";
import { useNavigate } from "react-router-dom";
import { api } from "../api/client";
import type { Bot, Overview } from "../api/types";
import { nfmt } from "../lib/format";
import { toast } from "../lib/toast";
import { PageSkeleton } from "../components/StateViews";

export default function Dashboard() {
  const navigate = useNavigate();
  const [bots, setBots] = useState<Bot[]>([]);
  const [overview, setOverview] = useState<Overview | null>(null);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [botList, usage] = await Promise.all([
        api<unknown>("GET", "/bots"),
        api<Overview>("GET", "/monitoring/me"),
      ]);

      if (!Array.isArray(botList)) {
        throw new Error("API /bots trả về dữ liệu không hợp lệ. Hãy khởi động lại frontend và backend.");
      }

      setBots(botList as Bot[]);
      setOverview(usage);
    } catch (error) {
      toast.error((error as Error).message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  const filtered = useMemo(() => {
    const query = search.trim().toLowerCase();
    return query ? bots.filter((bot) => `${bot.name} ${bot.industry || ""}`.toLowerCase().includes(query)) : bots;
  }, [bots, search]);

  const activeBots = bots.filter((bot) => bot.status === "active").length;
  const columns: ColumnsType<Bot> = [
    { title: "Bot", render: (_, bot) => <Space><span className="t3-bot-icon"><RobotOutlined /></span><div><Typography.Text strong>{bot.name}</Typography.Text><div className="desc">{bot.industry || "Chưa cập nhật ngành"}</div></div></Space> },
    { title: "Trạng thái", render: (_, bot) => <Tag color={bot.status === "active" ? "success" : bot.status === "paused" ? "warning" : "default"}>{bot.status === "active" ? "Đang chạy" : bot.status === "paused" ? "Tạm dừng" : "Nháp"}</Tag> },
    { title: "Nền tảng AI", render: (_, bot) => bot.llm_provider || "Mặc định" },
    { title: "Thao tác", align: "right", render: (_, bot) => <Button icon={<EyeOutlined />} onClick={() => navigate(`/bots/${bot.id}`)}>Chi tiết</Button> },
  ];

  if (loading) return <PageSkeleton rows={8} />;

  return <div className="t3-dashboard">
    <div className="t3-page-heading">
      <div><Typography.Title level={2}>Bot của tôi</Typography.Title><Typography.Text type="secondary">Quản lý trợ lý AI và theo dõi hoạt động trong tháng.</Typography.Text></div>
      <Button type="primary" size="large" icon={<PlusOutlined />} onClick={() => navigate("/bots/new")}>Tạo bot mới</Button>
    </div>
    <div className="t3-dash-kpi-grid">
      <div className="t3-kpi-card"><div className="t3-kpi-top"><span className="t3-kpi-label-lg">Tổng số bot</span><span className="t3-kpi-icon is-blue"><RobotOutlined /></span></div><div className="t3-kpi-value">{bots.length}</div></div>
      <div className="t3-kpi-card"><div className="t3-kpi-top"><span className="t3-kpi-label-lg">Bot đang chạy</span><span className="t3-kpi-icon is-green"><ThunderboltOutlined /></span></div><div className="t3-kpi-value">{activeBots}</div></div>
      <div className="t3-kpi-card"><div className="t3-kpi-top"><span className="t3-kpi-label-lg">Lượt chat tháng này</span><span className="t3-kpi-icon is-blue"><MessageOutlined /></span></div><div className="t3-kpi-value">{nfmt(overview?.total_chats || 0)}</div></div>
      <div className="t3-kpi-card"><div className="t3-kpi-top"><span className="t3-kpi-label-lg">Token đã dùng</span><span className="t3-kpi-icon is-amber"><ThunderboltOutlined /></span></div><div className="t3-kpi-value">{nfmt(overview?.total_tokens || 0)}</div></div>
    </div>
    <Card className="t3-bot-panel" title="Danh sách bot" extra={<Input allowClear prefix={<SearchOutlined />} placeholder="Tìm theo tên bot, ngành..." value={search} onChange={(event) => setSearch(event.target.value)} style={{ width: 280 }} />}>
      <Table rowKey="id" dataSource={filtered} columns={columns} pagination={false} locale={{ emptyText: <Empty description="Chưa có bot nào" /> }} />
    </Card>
  </div>;
}
