// KnowledgeManager — trang quản lý kho tri thức của 1 bot (/bots/:id/knowledge).
// Khách tự quản lý KB không cần vào Dify: xem/sửa nội dung, bật/tắt, thêm (tệp/text/Q&A),
// xoá, thử hỏi. Tự refresh trạng thái khi còn tài liệu đang lập chỉ mục.

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Alert,
  App as AntApp,
  Button,
  Card,
  Drawer,
  Empty,
  Input,
  Space,
  Spin,
  Switch,
  Table,
  Tabs,
  Tag,
  Tooltip,
  Typography,
  Upload,
} from "antd";
import type { ColumnsType } from "antd/es/table";
import type { UploadProps } from "antd";
import {
  ArrowLeftOutlined,
  DeleteOutlined,
  EditOutlined,
  EyeOutlined,
  InboxOutlined,
  PlusOutlined,
  ReloadOutlined,
  SaveOutlined,
  ThunderboltOutlined,
} from "@ant-design/icons";
import { useNavigate, useParams } from "react-router-dom";
import { api, apiUpload } from "../api/client";
import type { HitTestOut, KnowledgeContent, KnowledgeDoc, QAPair } from "../api/types";
import { toast } from "../lib/toast";
import { nfmt } from "../lib/format";
import { KB_DOC_TYPE_LABEL, KB_STATUS } from "../lib/constants";
import { PageSkeleton } from "../components/StateViews";

const SOURCE_COLOR: Record<string, string> = {
  file: "blue",
  text: "geekblue",
  qa: "purple",
  generated: "green",
};

export default function KnowledgeManager() {
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const { modal } = AntApp.useApp();

  const [docs, setDocs] = useState<KnowledgeDoc[]>([]);
  const [loading, setLoading] = useState(true);
  const [togglingId, setTogglingId] = useState<string | null>(null);
  const pollRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  // thêm: text / qa
  const [textTitle, setTextTitle] = useState("");
  const [textBody, setTextBody] = useState("");
  const [addingText, setAddingText] = useState(false);
  const [qaTitle, setQaTitle] = useState("");
  const [pairs, setPairs] = useState<QAPair[]>([{ q: "", a: "" }]);
  const [addingQa, setAddingQa] = useState(false);

  // thử hỏi
  const [htQuery, setHtQuery] = useState("");
  const [htTesting, setHtTesting] = useState(false);
  const [htHits, setHtHits] = useState<HitTestOut["records"] | null>(null);

  // drawer xem/sửa
  const [drawerDoc, setDrawerDoc] = useState<KnowledgeDoc | null>(null);
  const [content, setContent] = useState<KnowledgeContent | null>(null);
  const [editTitle, setEditTitle] = useState("");
  const [editText, setEditText] = useState("");
  const [contentLoading, setContentLoading] = useState(false);
  const [saving, setSaving] = useState(false);

  const loadDocs = useCallback(async () => {
    try {
      const data = await api<KnowledgeDoc[]>("GET", `/bots/${id}/knowledge`);
      setDocs(data);
    } catch (e) {
      toast.error((e as Error).message);
    }
  }, [id]);

  useEffect(() => {
    let alive = true;
    (async () => {
      setLoading(true);
      await loadDocs();
      if (alive) setLoading(false);
    })();
    return () => {
      alive = false;
    };
  }, [loadDocs]);

  // tự refresh khi còn tài liệu đang lập chỉ mục
  useEffect(() => {
    const busy = docs.some((d) => d.status === "indexing" || d.status === "queued");
    if (busy) {
      pollRef.current = setTimeout(() => void loadDocs(), 3000);
    }
    return () => {
      if (pollRef.current) clearTimeout(pollRef.current);
    };
  }, [docs, loadDocs]);

  const stats = useMemo(() => {
    const completed = docs.filter((d) => d.status === "completed").length;
    const errored = docs.filter((d) => d.status === "error").length;
    const indexing = docs.filter((d) => d.status === "indexing" || d.status === "queued").length;
    return { total: docs.length, completed, errored, indexing };
  }, [docs]);

  // ---- thao tác ----
  const toggleEnabled = async (doc: KnowledgeDoc, enabled: boolean) => {
    setTogglingId(doc.id);
    try {
      await api("PATCH", `/bots/${id}/knowledge/${doc.id}/status`, { enabled });
      setDocs((prev) => prev.map((d) => (d.id === doc.id ? { ...d, enabled } : d)));
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setTogglingId(null);
    }
  };

  const deleteDoc = (doc: KnowledgeDoc) => {
    modal.confirm({
      title: "Xoá tài liệu khỏi kho tri thức?",
      content: `"${doc.title}" sẽ bị xoá vĩnh viễn khỏi kho tri thức của bot.`,
      okText: "Xoá",
      cancelText: "Huỷ",
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          await api("DELETE", `/bots/${id}/knowledge/${doc.id}`);
          toast.success("Đã xoá tài liệu.");
          await loadDocs();
        } catch (e) {
          toast.error((e as Error).message);
          throw e;
        }
      },
    });
  };

  const addText = async () => {
    if (!textTitle.trim() || !textBody.trim()) {
      toast.error("Nhập tiêu đề và nội dung.");
      return;
    }
    setAddingText(true);
    try {
      await api("POST", `/bots/${id}/knowledge/text`, { title: textTitle.trim(), text: textBody });
      toast.success("Đã thêm tài liệu.");
      setTextTitle("");
      setTextBody("");
      await loadDocs();
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setAddingText(false);
    }
  };

  const addQa = async () => {
    const valid = pairs.filter((p) => p.q.trim() || p.a.trim());
    if (!valid.length) {
      toast.error("Nhập ít nhất một cặp Hỏi - Đáp.");
      return;
    }
    setAddingQa(true);
    try {
      await api("POST", `/bots/${id}/knowledge/qa`, {
        title: qaTitle.trim() || undefined,
        pairs: valid,
      });
      toast.success("Đã thêm Hỏi - Đáp.");
      setQaTitle("");
      setPairs([{ q: "", a: "" }]);
      await loadDocs();
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setAddingQa(false);
    }
  };

  const uploadProps: UploadProps = {
    multiple: false,
    showUploadList: false,
    beforeUpload: (file) => {
      const fd = new FormData();
      fd.append("file", file);
      (async () => {
        try {
          await apiUpload(`/bots/${id}/knowledge/file`, fd);
          toast.success("Đã tải tệp lên kho tri thức.");
          await loadDocs();
        } catch (e) {
          toast.error((e as Error).message);
        }
      })();
      return Upload.LIST_IGNORE;
    },
  };

  const runHitTest = async () => {
    if (!htQuery.trim()) return;
    setHtTesting(true);
    setHtHits(null);
    try {
      const out = await api<HitTestOut>("POST", `/bots/${id}/knowledge/hit-test`, {
        query: htQuery.trim(),
      });
      setHtHits(out.records);
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setHtTesting(false);
    }
  };

  // ---- drawer xem/sửa ----
  const openDoc = async (doc: KnowledgeDoc) => {
    setDrawerDoc(doc);
    setContent(null);
    setEditTitle(doc.title);
    setEditText("");
    setContentLoading(true);
    try {
      const c = await api<KnowledgeContent>("GET", `/bots/${id}/knowledge/${doc.id}/content`);
      setContent(c);
      setEditText(c.content);
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setContentLoading(false);
    }
  };

  const saveEdit = async () => {
    if (!drawerDoc) return;
    if (!editText.trim()) {
      toast.error("Nội dung không được để trống.");
      return;
    }
    setSaving(true);
    try {
      await api("PUT", `/bots/${id}/knowledge/${drawerDoc.id}/text`, {
        title: editTitle.trim() || undefined,
        text: editText,
      });
      toast.success("Đã lưu nội dung. Bot đang học lại tài liệu này.");
      setDrawerDoc(null);
      await loadDocs();
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setSaving(false);
    }
  };

  const replaceFileProps: UploadProps = {
    multiple: false,
    showUploadList: false,
    beforeUpload: (file) => {
      if (!drawerDoc) return Upload.LIST_IGNORE;
      const fd = new FormData();
      fd.append("file", file);
      (async () => {
        try {
          await apiUpload(`/bots/${id}/knowledge/${drawerDoc.id}/file`, fd);
          toast.success("Đã thay tệp. Bot đang học lại.");
          setDrawerDoc(null);
          await loadDocs();
        } catch (e) {
          toast.error((e as Error).message);
        }
      })();
      return Upload.LIST_IGNORE;
    },
  };

  const columns: ColumnsType<KnowledgeDoc> = [
    {
      title: "Tài liệu",
      render: (_, d) => (
        <Space direction="vertical" size={0}>
          <Typography.Text strong>{d.title}</Typography.Text>
          <Tag color={SOURCE_COLOR[d.source_type] || "default"} style={{ marginTop: 4 }}>
            {KB_DOC_TYPE_LABEL[d.source_type] || d.source_type}
          </Tag>
        </Space>
      ),
    },
    {
      title: "Trạng thái",
      width: 120,
      render: (_, d) => {
        const s = KB_STATUS[d.status] ?? KB_STATUS.queued;
        return <Tag color={s.color}>{s.label}</Tag>;
      },
    },
    {
      title: "Đang dùng",
      width: 110,
      render: (_, d) => (
        <Switch
          checked={d.enabled}
          loading={togglingId === d.id}
          onChange={(v) => void toggleEnabled(d, v)}
          checkedChildren="Bật"
          unCheckedChildren="Tắt"
        />
      ),
    },
    {
      title: "Dung lượng",
      width: 120,
      render: (_, d) => <Typography.Text type="secondary">{nfmt(d.char_count)} ký tự</Typography.Text>,
    },
    {
      title: "Thao tác",
      width: 130,
      align: "right",
      render: (_, d) => (
        <Space>
          <Tooltip title={d.editable ? "Xem / Sửa" : "Xem"}>
            <Button
              size="small"
              className="t3-icon-action is-primary"
              icon={d.editable ? <EditOutlined /> : <EyeOutlined />}
              onClick={() => void openDoc(d)}
              aria-label="Xem hoặc sửa tài liệu"
            />
          </Tooltip>
          <Tooltip title="Xoá">
            <Button
              size="small"
              className="t3-icon-action is-danger"
              icon={<DeleteOutlined />}
              onClick={() => deleteDoc(d)}
              aria-label="Xoá tài liệu"
            />
          </Tooltip>
        </Space>
      ),
    },
  ];

  if (loading) {
    return (
      <Card>
        <PageSkeleton rows={6} />
      </Card>
    );
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <Space>
        <Button icon={<ArrowLeftOutlined />} onClick={() => navigate(`/bots/${id}`)}>
          Về trang bot
        </Button>
        <Typography.Title level={3} style={{ margin: 0 }}>
          Kho tri thức
        </Typography.Title>
      </Space>

      {stats.errored > 0 && (
        <Alert
          type="error"
          showIcon
          message={`${stats.errored} tài liệu lập chỉ mục lỗi`}
          description="Thử xoá rồi thêm lại tài liệu, hoặc sửa nội dung để bot học lại."
        />
      )}

      <Card
        title="Thêm tài liệu"
        extra={
          <Tooltip title="Làm mới danh sách">
            <Button icon={<ReloadOutlined />} onClick={() => void loadDocs()} />
          </Tooltip>
        }
      >
        <Tabs
          items={[
            {
              key: "file",
              label: "Tải tệp",
              children: (
                <Upload.Dragger {...uploadProps}>
                  <p className="ant-upload-drag-icon">
                    <InboxOutlined />
                  </p>
                  <p className="ant-upload-text">Kéo - thả tệp vào đây, hoặc bấm để chọn</p>
                  <p className="ant-upload-hint">Hỗ trợ PDF, Word, Excel, TXT, CSV… (≤ 15MB)</p>
                </Upload.Dragger>
              ),
            },
            {
              key: "text",
              label: "Dán nội dung",
              children: (
                <Space direction="vertical" style={{ width: "100%" }}>
                  <Input
                    placeholder="Tiêu đề tài liệu (VD: Chính sách bảo hành)"
                    value={textTitle}
                    onChange={(e) => setTextTitle(e.target.value)}
                  />
                  <Input.TextArea
                    rows={6}
                    placeholder="Dán nội dung tài liệu vào đây…"
                    value={textBody}
                    onChange={(e) => setTextBody(e.target.value)}
                  />
                  <Button
                    type="primary"
                    icon={<PlusOutlined />}
                    loading={addingText}
                    onClick={() => void addText()}
                  >
                    Thêm vào kho tri thức
                  </Button>
                </Space>
              ),
            },
            {
              key: "qa",
              label: "Hỏi - Đáp",
              children: (
                <Space direction="vertical" style={{ width: "100%" }}>
                  <Input
                    placeholder="Tiêu đề (tuỳ chọn, VD: Câu hỏi thường gặp)"
                    value={qaTitle}
                    onChange={(e) => setQaTitle(e.target.value)}
                  />
                  {pairs.map((p, i) => (
                    <Card key={i} size="small" style={{ background: "var(--t3-soft-fill)" }}>
                      <Space direction="vertical" size={6} style={{ width: "100%" }}>
                        <Input
                          placeholder="Khách hỏi…"
                          value={p.q}
                          onChange={(e) =>
                            setPairs((prev) => prev.map((x, j) => (j === i ? { ...x, q: e.target.value } : x)))
                          }
                        />
                        <Input.TextArea
                          rows={2}
                          placeholder="Trả lời…"
                          value={p.a}
                          onChange={(e) =>
                            setPairs((prev) => prev.map((x, j) => (j === i ? { ...x, a: e.target.value } : x)))
                          }
                        />
                        {pairs.length > 1 && (
                          <Button
                            size="small"
                            type="text"
                            danger
                            icon={<DeleteOutlined />}
                            onClick={() => setPairs((prev) => prev.filter((_, j) => j !== i))}
                          >
                            Xoá cặp
                          </Button>
                        )}
                      </Space>
                    </Card>
                  ))}
                  <Space>
                    <Button
                      type="dashed"
                      icon={<PlusOutlined />}
                      onClick={() => setPairs((prev) => [...prev, { q: "", a: "" }])}
                    >
                      Thêm cặp
                    </Button>
                    <Button type="primary" loading={addingQa} onClick={() => void addQa()}>
                      Lưu vào kho tri thức
                    </Button>
                  </Space>
                </Space>
              ),
            },
          ]}
        />
      </Card>

      <Card title={`Tài liệu (${stats.total}) · đã học ${stats.completed}${stats.indexing ? ` · đang học ${stats.indexing}` : ""}`}>
        <Table
          rowKey="id"
          dataSource={docs}
          columns={columns}
          pagination={false}
          size="small"
          locale={{ emptyText: <Empty description="Chưa có tài liệu nào. Thêm ở trên để bắt đầu." /> }}
        />
      </Card>

      <Card
        title={
          <Space>
            <ThunderboltOutlined />
            <span>Thử hỏi bot</span>
          </Space>
        }
      >
        <Space.Compact style={{ width: "100%" }}>
          <Input
            value={htQuery}
            placeholder="VD: Bảng giá dịch vụ thế nào?"
            onChange={(e) => setHtQuery(e.target.value)}
            onPressEnter={() => void runHitTest()}
          />
          <Button type="primary" loading={htTesting} onClick={() => void runHitTest()}>
            Thử hỏi
          </Button>
        </Space.Compact>
        {htHits != null && (
          <div style={{ marginTop: 12 }}>
            {htHits.length ? (
              htHits.map((r, i) => (
                <Card key={i} size="small" style={{ background: "var(--t3-soft-fill)", marginBottom: 8 }}>
                  <Typography.Text>{r.content}</Typography.Text>
                </Card>
              ))
            ) : (
              <Empty description="Không tìm thấy nội dung liên quan." />
            )}
          </div>
        )}
      </Card>

      <Drawer
        title={drawerDoc?.title}
        width={620}
        open={drawerDoc != null}
        onClose={() => setDrawerDoc(null)}
        extra={
          content?.editable && (
            <Button type="primary" icon={<SaveOutlined />} loading={saving} onClick={() => void saveEdit()}>
              Lưu
            </Button>
          )
        }
      >
        {contentLoading ? (
          <div style={{ textAlign: "center", padding: 40 }}>
            <Spin />
          </div>
        ) : content ? (
          <Space direction="vertical" style={{ width: "100%" }} size="middle">
            {content.source === "segments" && (
              <Alert
                type="info"
                showIcon
                message="Nội dung ghép từ các đoạn đã lập chỉ mục"
                description={
                  content.editable
                    ? "Bạn có thể sửa rồi lưu để ghi đè."
                    : "Tài liệu nguồn tệp chỉ xem được. Muốn đổi nội dung, hãy thay tệp bên dưới."
                }
              />
            )}
            {content.editable ? (
              <>
                <div>
                  <Typography.Text strong>Tiêu đề</Typography.Text>
                  <Input value={editTitle} onChange={(e) => setEditTitle(e.target.value)} />
                </div>
                <div>
                  <Typography.Text strong>Nội dung</Typography.Text>
                  <Input.TextArea
                    autoSize={{ minRows: 12, maxRows: 28 }}
                    value={editText}
                    onChange={(e) => setEditText(e.target.value)}
                  />
                </div>
              </>
            ) : (
              <>
                <Input.TextArea autoSize={{ minRows: 12, maxRows: 28 }} value={content.content} readOnly />
                <Upload {...replaceFileProps}>
                  <Button icon={<ReloadOutlined />}>Thay tệp</Button>
                </Upload>
              </>
            )}
          </Space>
        ) : (
          <Empty description="Không có nội dung." />
        )}
      </Drawer>
    </div>
  );
}
