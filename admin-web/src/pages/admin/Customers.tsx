import { useCallback, useEffect, useMemo, useState } from "react";
import { Avatar, Card, Input, Table, Tag, Typography } from "antd";
import type { ColumnsType } from "antd/es/table";
import { SearchOutlined, TeamOutlined } from "@ant-design/icons";
import { api } from "../../api/client";
import type { CustomerAdmin } from "../../api/types";
import { fmtDate } from "../../lib/format";
import { toast } from "../../lib/toast";
import { PageSkeleton } from "../../components/StateViews";

export default function Customers() {
  const [customers, setCustomers] = useState<CustomerAdmin[]>([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState("");
  const load = useCallback(async () => {
    setLoading(true);
    try { setCustomers(await api<CustomerAdmin[]>("GET", "/admin/customers")); }
    catch (error) { toast.error((error as Error).message); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return q ? customers.filter((item) => `${item.name || ""} ${item.email} ${item.phone || ""}`.toLowerCase().includes(q)) : customers;
  }, [customers, search]);
  const columns: ColumnsType<CustomerAdmin> = [
    { title: "Khách hàng", render: (_, item) => <div className="t3-customer-identity"><Avatar icon={<TeamOutlined />} /><div><Typography.Text strong>{item.name || "Chưa cập nhật tên"}</Typography.Text><div className="desc">{item.email}</div></div></div> },
    { title: "Điện thoại", dataIndex: "phone", render: (value) => value || "—" },
    { title: "Số bot", dataIndex: "bot_count", align: "center" },
    { title: "Vai trò", render: (_, item) => <Tag color={item.is_admin ? "purple" : "blue"}>{item.is_admin ? "Quản trị viên" : "Khách hàng"}</Tag> },
    { title: "Trạng thái", render: (_, item) => <Tag color={item.is_active ? "success" : "error"}>{item.is_active ? "Hoạt động" : "Đã khóa"}</Tag> },
    { title: "Ngày tạo", dataIndex: "created_at", render: (value) => fmtDate(value) },
  ];
  if (loading) return <PageSkeleton rows={8} />;
  return <div className="t3-customers-page"><div className="t3-page-heading"><div><Typography.Title level={2}>Khách hàng</Typography.Title><Typography.Text type="secondary">Danh sách tài khoản đang sử dụng hệ thống.</Typography.Text></div></div><Card className="t3-customers-panel" title={`${filtered.length} khách hàng`} extra={<Input prefix={<SearchOutlined />} allowClear placeholder="Tìm tên, email, điện thoại" value={search} onChange={(event) => setSearch(event.target.value)} style={{ width: 280 }} />}><Table rowKey="id" columns={columns} dataSource={filtered} pagination={{ pageSize: 10 }} /></Card></div>;
}
