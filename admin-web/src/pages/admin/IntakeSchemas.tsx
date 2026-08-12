// IntakeSchemas (admin) — quản lý bộ câu hỏi khảo sát: KHỐI CHUNG + KHỐI NGÀNH.
// Khối chung dùng mọi ngành (đầu/cuối form); khối ngành là phần đặc thù admin tự thêm.

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Alert,
  App as AntApp,
  Button,
  Card,
  Divider,
  Drawer,
  Input,
  Space,
  Switch,
  Table,
  Tabs,
  Tag,
  Typography,
} from "antd";
import type { ColumnsType } from "antd/es/table";
import { BulbOutlined, DeleteOutlined, EditOutlined, PlusOutlined, SaveOutlined } from "@ant-design/icons";
import { api } from "../../api/client";
import type {
  CommonSchema,
  IntakeSchemaAdmin,
  IntakeSection,
  SchemaGenerateResult,
} from "../../api/types";
import { toast } from "../../lib/toast";
import SchemaEditor from "../../components/SchemaEditor";

const countQuestions = (sections: IntakeSection[]) =>
  sections.reduce((n, s) => n + (s.questions?.length || 0), 0);

export default function IntakeSchemas() {
  const { modal } = AntApp.useApp();

  // khối chung
  const [commonLabel, setCommonLabel] = useState("Khối câu hỏi chung");
  const [commonSections, setCommonSections] = useState<IntakeSection[]>([]);
  const [commonSaving, setCommonSaving] = useState(false);

  // khối ngành
  const [industries, setIndustries] = useState<IntakeSchemaAdmin[]>([]);
  const [loading, setLoading] = useState(true);

  // drawer soạn ngành
  const [editing, setEditing] = useState<null | "__new__" | string>(null);
  const [formKey, setFormKey] = useState("");
  const [formLabel, setFormLabel] = useState("");
  const [formSections, setFormSections] = useState<IntakeSection[]>([]);
  const [formSaving, setFormSaving] = useState(false);
  const [formDirty, setFormDirty] = useState(false); // có sửa chưa lưu trong drawer ngành
  const [genName, setGenName] = useState("");
  const [genLoading, setGenLoading] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [common, list] = await Promise.all([
        api<CommonSchema>("GET", "/admin/intake-schemas/common"),
        api<IntakeSchemaAdmin[]>("GET", "/admin/intake-schemas"),
      ]);
      setCommonLabel(common.label);
      setCommonSections(common.sections || []);
      setIndustries(list);
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const saveCommon = async () => {
    setCommonSaving(true);
    try {
      await api("PUT", "/admin/intake-schemas/common", {
        label: commonLabel,
        sections: commonSections,
      });
      toast.success("Đã lưu khối câu hỏi chung. Áp dụng cho mọi ngành.");
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setCommonSaving(false);
    }
  };

  const openNew = () => {
    setEditing("__new__");
    setFormKey("");
    setFormLabel("");
    setFormSections([]);
    setGenName("");
    setFormDirty(false);
  };

  const openEdit = (row: IntakeSchemaAdmin) => {
    setEditing(row.industry_key);
    setFormKey(row.industry_key);
    setFormLabel(row.label);
    setFormSections(row.sections || []);
    setGenName(row.label);
    setFormDirty(false);
  };

  // Đóng drawer: nếu còn thay đổi chưa lưu thì hỏi xác nhận lưu hay thoát.
  const closeForm = () => {
    if (!formDirty) {
      setEditing(null);
      return;
    }
    modal.confirm({
      title: "Chưa lưu thay đổi",
      content: "Bạn có thay đổi chưa lưu trong bộ câu hỏi này. Lưu lại trước khi đóng?",
      okText: "Lưu",
      cancelText: "Thoát không lưu",
      onOk: () => saveForm(),
      onCancel: () => setEditing(null),
    });
  };

  const aiSuggest = async () => {
    if (!genName.trim()) {
      toast.error("Nhập tên ngành để AI gợi ý.");
      return;
    }
    setGenLoading(true);
    try {
      const out = await api<SchemaGenerateResult>("POST", "/admin/intake-schemas/generate", {
        industry_name: genName.trim(),
      });
      if (out.sections.length) {
        setFormSections(out.sections);
        setFormDirty(true);
        toast.success("Đã đổ gợi ý vào trình soạn. Hãy kiểm tra & sửa trước khi lưu.");
      }
      if (out.note) toast.info(out.note);
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setGenLoading(false);
    }
  };

  const saveForm = async () => {
    if (editing === "__new__" && !formKey.trim()) {
      toast.error("Nhập mã ngành (không dấu, vd: spa).");
      return;
    }
    if (!formLabel.trim()) {
      toast.error("Nhập tên ngành hiển thị.");
      return;
    }
    setFormSaving(true);
    try {
      if (editing === "__new__") {
        await api("POST", "/admin/intake-schemas", {
          industry_key: formKey.trim(),
          label: formLabel.trim(),
          sections: formSections,
        });
      } else {
        await api("PUT", `/admin/intake-schemas/${editing}`, {
          label: formLabel.trim(),
          sections: formSections,
        });
      }
      toast.success("Đã lưu ngành.");
      setFormDirty(false);
      setEditing(null);
      await load();
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setFormSaving(false);
    }
  };

  const toggleActive = async (row: IntakeSchemaAdmin, is_active: boolean) => {
    try {
      await api("PUT", `/admin/intake-schemas/${row.industry_key}`, { is_active });
      setIndustries((prev) =>
        prev.map((r) => (r.industry_key === row.industry_key ? { ...r, is_active } : r)),
      );
    } catch (e) {
      toast.error((e as Error).message);
    }
  };

  const deleteIndustry = (row: IntakeSchemaAdmin) => {
    modal.confirm({
      title: "Xoá ngành?",
      content: `Bộ câu hỏi đặc thù của "${row.label}" sẽ bị xoá. Khách đang dùng ngành này sẽ chuyển về bộ mặc định.`,
      okText: "Xoá",
      cancelText: "Huỷ",
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          await api("DELETE", `/admin/intake-schemas/${row.industry_key}`);
          toast.success("Đã xoá ngành.");
          await load();
        } catch (e) {
          toast.error((e as Error).message);
          throw e;
        }
      },
    });
  };

  // khối chung chỉ-đọc làm ngữ cảnh khi soạn ngành
  const commonContext = useMemo(() => {
    const lead = commonSections.filter((s) => s.placement !== "trail");
    const trail = commonSections.filter((s) => s.placement === "trail");
    return { lead, trail };
  }, [commonSections]);

  const columns: ColumnsType<IntakeSchemaAdmin> = [
    {
      title: "Ngành",
      render: (_, r) => (
        <Space direction="vertical" size={0}>
          <Typography.Text strong>{r.label}</Typography.Text>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            {r.industry_key}
          </Typography.Text>
        </Space>
      ),
    },
    {
      title: "Số câu đặc thù",
      width: 130,
      render: (_, r) => <Tag>{countQuestions(r.sections)} câu</Tag>,
    },
    {
      title: "Hiển thị cho khách",
      width: 150,
      render: (_, r) => (
        <Switch
          checked={r.is_active}
          checkedChildren="Bật"
          unCheckedChildren="Tắt"
          onChange={(v) => void toggleActive(r, v)}
        />
      ),
    },
    {
      title: "Thao tác",
      width: 120,
      align: "right",
      render: (_, r) => (
        <Space size={6} className="t3-action-group">
          <Button
            size="small"
            className="t3-icon-action"
            icon={<EditOutlined />}
            onClick={() => openEdit(r)}
            aria-label={`Sửa ${r.label || "ngành nghề"}`}
          />
          <Button
            size="small"
            className="t3-icon-action is-danger"
            icon={<DeleteOutlined />}
            onClick={() => deleteIndustry(r)}
            aria-label={`Xóa ${r.label || "ngành nghề"}`}
          />
        </Space>
      ),
    },
  ];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <Typography.Title level={3} style={{ margin: 0 }}>
        Câu hỏi khảo sát
      </Typography.Title>

      <Tabs
        items={[
          {
            key: "industries",
            label: "Theo ngành",
            children: (
              <Card
                title="Bộ câu hỏi đặc thù theo ngành"
                extra={
                  <Button type="primary" icon={<PlusOutlined />} onClick={openNew}>
                    Tạo ngành
                  </Button>
                }
              >
                <Alert
                  style={{ marginBottom: 12 }}
                  type="info"
                  showIcon
                  message="Form khách = Khối chung (đầu) → Câu hỏi ngành → Khối chung (cuối)"
                />
                <Table
                  rowKey="industry_key"
                  loading={loading}
                  dataSource={industries}
                  columns={columns}
                  pagination={false}
                  size="small"
                />
              </Card>
            ),
          },
          {
            key: "common",
            label: "Khối chung",
            children: (
              <Card
                title="Khối câu hỏi chung (mọi ngành dùng)"
                extra={
                  <Button type="primary" icon={<SaveOutlined />} loading={commonSaving} onClick={() => void saveCommon()}>
                    Lưu khối chung
                  </Button>
                }
              >
                <Alert
                  style={{ marginBottom: 12 }}
                  type="warning"
                  showIcon
                  message="Sửa khối chung sẽ áp dụng cho TẤT CẢ ngành. Mỗi mục đặt ở 'Đầu form' hoặc 'Cuối form'."
                />
                <Input
                  addonBefore="Tên khối"
                  value={commonLabel}
                  style={{ marginBottom: 12, maxWidth: 360 }}
                  onChange={(e) => setCommonLabel(e.target.value)}
                />
                <SchemaEditor sections={commonSections} onChange={setCommonSections} showPlacement />
              </Card>
            ),
          },
        ]}
      />

      <Drawer
        title={editing === "__new__" ? "Tạo ngành mới" : `Sửa ngành: ${formLabel}`}
        width={760}
        open={editing != null}
        onClose={closeForm}
        extra={
          <Button type="primary" icon={<SaveOutlined />} loading={formSaving} onClick={() => void saveForm()}>
            Lưu
          </Button>
        }
      >
        <Space direction="vertical" size="middle" style={{ width: "100%" }}>
          <Space wrap>
            <Input
              addonBefore="Mã ngành"
              value={formKey}
              disabled={editing !== "__new__"}
              placeholder="vd: spa (không dấu)"
              style={{ width: 240 }}
              onChange={(e) => {
                setFormKey(e.target.value);
                setFormDirty(true);
              }}
            />
            <Input
              addonBefore="Tên hiển thị"
              value={formLabel}
              placeholder="vd: Spa / Thẩm mỹ viện"
              style={{ width: 320 }}
              onChange={(e) => {
                setFormLabel(e.target.value);
                setFormDirty(true);
              }}
            />
          </Space>

          <Card size="small" style={{ background: "var(--t3-soft-fill)" }}>
            <Space.Compact style={{ width: "100%" }}>
              <Input
                addonBefore="AI gợi ý cho ngành"
                value={genName}
                placeholder="Mô tả ngành, vd: phòng khám da liễu"
                onChange={(e) => setGenName(e.target.value)}
              />
              <Button icon={<BulbOutlined />} loading={genLoading} onClick={() => void aiSuggest()}>
                Gợi ý
              </Button>
            </Space.Compact>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              AI chỉ gợi ý phần đặc thù (dịch vụ/giá, chính sách…). Bạn kiểm tra & sửa trước khi lưu.
            </Typography.Text>
          </Card>

          <Alert
            type="info"
            showIcon
            message="Khối chung (đầu): "
            description={
              <Space direction="vertical" size={0}>
                <Typography.Text type="secondary">
                  Đầu form: {commonContext.lead.map((s) => s.title).join(", ") || "—"}
                </Typography.Text>
                <Typography.Text type="secondary">
                  Cuối form: {commonContext.trail.map((s) => s.title).join(", ") || "—"}
                </Typography.Text>
                <Typography.Text type="secondary">
                  (Không đặt lại các câu này ở đây; mã câu hỏi không được trùng khối chung.)
                </Typography.Text>
              </Space>
            }
          />

          <Divider plain style={{ margin: 0 }}>
            <Typography.Text strong>Câu hỏi đặc thù của ngành</Typography.Text>
          </Divider>
          <SchemaEditor
            sections={formSections}
            onChange={(s) => {
              setFormSections(s);
              setFormDirty(true);
            }}
          />
        </Space>
      </Drawer>
    </div>
  );
}
