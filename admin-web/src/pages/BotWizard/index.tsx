import { useCallback, useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Alert,
  App as AntApp,
  Button,
  Card,
  Collapse,
  Grid,
  Input,
  Space,
  Steps,
  Table,
  Tabs,
  Tag,
  Typography,
  Upload,
} from "antd";
import type { ColumnsType } from "antd/es/table";
import type { UploadProps } from "antd";
import {
  ArrowLeftOutlined,
  ArrowRightOutlined,
  CheckOutlined,
  DeleteOutlined,
  EyeInvisibleOutlined,
  EyeOutlined,
  FileTextOutlined,
  InboxOutlined,
  KeyOutlined,
  MessageOutlined,
  PlusOutlined,
  RobotOutlined,
  SendOutlined,
} from "@ant-design/icons";
import { useNavigate, useParams } from "react-router-dom";
import { api, apiUpload } from "../../api/client";
import type {
  Bot,
  HitTestOut,
  HitTestRecord,
  KnowledgeDoc,
  ProvisionStatus,
  QAPair,
  ShopInfo,
  TestChatOut,
  Tone,
  TelegramLink,
} from "../../api/types";
import { toast } from "../../lib/toast";
import { KB_DOC_TYPE_LABEL, KB_STATUS, TONES } from "../../lib/constants";
import { queryKeys } from "../../lib/queryKeys";
import { EmptyState, PageSkeleton } from "../../components/StateViews";
import IntakeWizard from "../../components/IntakeWizard";

interface ChatMsg {
  role: "user" | "bot";
  text: string;
}

const isProvisionPolling = (status?: string | null) =>
  status === "pending" || status === "provisioning";

const isKnowledgePolling = (docs?: KnowledgeDoc[]) =>
  (docs || []).some((d) => d.status === "indexing" || d.status === "queued");

export default function BotWizard() {
  const { id } = useParams();
  const navigate = useNavigate();
  const { modal } = AntApp.useApp();
  const queryClient = useQueryClient();
  const screens = Grid.useBreakpoint();
  const isMobile = screens.md === false;

  // ---- form bot ----
  const [botId, setBotId] = useState<string | null>(id ?? null);
  const [loadingBot, setLoadingBot] = useState<boolean>(!!id);
  const [step, setStep] = useState(1);
  const [saving, setSaving] = useState(false);

  // ---- tình trạng phần phỏng vấn (IntakeWizard báo lên) ----
  const [intakeMissing, setIntakeMissing] = useState<string[]>([]);
  const [intakeGenerated, setIntakeGenerated] = useState(false);
  const [showIntake, setShowIntake] = useState(true); // ẩn/hiện panel phỏng vấn tri thức
  const handleIntakeValidity = useCallback(
    (v: { missing: string[]; generated: boolean }) => {
      setIntakeMissing(v.missing);
      setIntakeGenerated(v.generated);
    },
    [],
  );

  const [name, setName] = useState("");
  const [industry, setIndustry] = useState("");
  const [tone, setTone] = useState<Tone>("than_thien");
  const [shop, setShop] = useState<ShopInfo>({});
  const [qaPairsLegacy, setQaPairsLegacy] = useState<QAPair[]>([]);

  // ---- provision ----
  const [provision, setProvision] = useState("pending");
  const [provError, setProvError] = useState<string | null>(null);
  const [kbReady, setKbReady] = useState(false);
  const [appReady, setAppReady] = useState(false);

  // ---- KB ----
  const [kbTab, setKbTab] = useState("file");
  const [textTitle, setTextTitle] = useState("");
  const [textBody, setTextBody] = useState("");
  const [textBusy, setTextBusy] = useState(false);
  const [qaDraft, setQaDraft] = useState<QAPair[]>([{ q: "", a: "" }]);
  const [qaBusy, setQaBusy] = useState(false);
  const [hitQuery, setHitQuery] = useState("");
  const [hitRecords, setHitRecords] = useState<HitTestRecord[] | null>(null);
  const [hitLoading, setHitLoading] = useState(false);

  // ---- chat thử ----
  const [testMsgs, setTestMsgs] = useState<ChatMsg[]>([]);
  const [testConv, setTestConv] = useState<string | null>(null);
  const [chatInput, setChatInput] = useState("");
  const [chatSending, setChatSending] = useState(false);
  const chatBoxRef = useRef<HTMLDivElement>(null);

  // ---- Telegram ----
  const [telegramToken, setTelegramToken] = useState("");
  const [telegramBusy, setTelegramBusy] = useState(false);
  const [telegramLink, setTelegramLink] = useState<TelegramLink | null>(null);

  const provisionQuery = useQuery<ProvisionStatus>({
    queryKey: queryKeys.botProvision(botId),
    queryFn: () => api<ProvisionStatus>("GET", `/bots/${botId}/provision-status`),
    enabled: !!botId && step >= 2,
    refetchInterval: (query) => {
      const data = query.state.data as ProvisionStatus | undefined;
      return isProvisionPolling(data?.status) ? 1500 : false;
    },
  });

  const kbDocsQuery = useQuery<KnowledgeDoc[]>({
    queryKey: queryKeys.botKnowledge(botId),
    queryFn: () =>
      api<KnowledgeDoc[]>("GET", `/bots/${botId}/knowledge`).catch(() => [] as KnowledgeDoc[]),
    enabled: !!botId && step === 2,
    refetchInterval: (query) => {
      const docs = query.state.data as KnowledgeDoc[] | undefined;
      return isKnowledgePolling(docs) ? 3000 : false;
    },
  });

  const kbDocs = kbDocsQuery.data || [];

  useEffect(() => {
    const s = provisionQuery.data;
    if (!s) return;
    setProvision(s.status);
    setProvError(s.error ?? null);
    setKbReady(s.kb_ready);
    setAppReady(s.app_ready);
  }, [provisionQuery.data]);

  // ===== load bot khi sửa =====
  useEffect(() => {
    let active = true;
    if (!id) {
      setLoadingBot(false);
      return;
    }
    (async () => {
      try {
        const bot = await api<Bot>("GET", `/bots/${id}`);
        if (!active) return;
        setBotId(bot.id);
        setName(bot.name || "");
        setIndustry(bot.industry || "");
        setTone((bot.tone as Tone) || "than_thien");
        setShop(bot.shop_info || {});
        setQaPairsLegacy(bot.qa_pairs || []);
        setProvision(bot.provision_status || "pending");
        setKbReady(["kb_ready", "ready"].includes(bot.provision_status || ""));
        setAppReady(bot.provision_status === "ready");
      } catch (e) {
        toast.error((e as Error).message);
        navigate("/");
      } finally {
        if (active) setLoadingBot(false);
      }
    })();
    return () => {
      active = false;
    };
  }, [id, navigate]);

  // ===== helpers API =====
  const saveBot = useCallback(async (): Promise<{ botId: string; provision: string }> => {
    const payload = {
      name: name.trim(),
      industry: industry.trim(),
      tone,
      shop_info: shop,
      qa_pairs: qaPairsLegacy,
    };
    let newId = botId;
    let prov: string;
    if (!botId) {
      const created = await api<Bot>("POST", "/bots", payload);
      newId = created.id;
      prov = created.provision_status || "pending";
    } else {
      const updated = await api<Bot>("PUT", `/bots/${botId}`, payload);
      prov = updated.provision_status || provision;
    }
    setBotId(newId);
    setProvision(prov);
    setKbReady((prev) => prev || ["kb_ready", "ready"].includes(prov));
    setAppReady(prov === "ready");
    return { botId: newId as string, provision: prov };
  }, [name, industry, tone, shop, qaPairsLegacy, botId, provision]);

  const refreshProvision = useCallback(async () => {
    if (!botId) return;
    await queryClient.invalidateQueries({ queryKey: queryKeys.botProvision(botId) });
  }, [botId, queryClient]);

  const refreshKBDocs = useCallback(async () => {
    if (!botId) return;
    await queryClient.invalidateQueries({ queryKey: queryKeys.botKnowledge(botId) });
  }, [botId, queryClient]);

  // ===== nạp dữ liệu theo bước =====
  useEffect(() => {
    if (step === 2 && botId) {
      void refreshKBDocs();
      void refreshProvision();
    }
    if (step === 3 && botId) {
      void refreshProvision();
    }
  }, [step, botId, refreshKBDocs, refreshProvision]);

  // cuộn khung chat xuống đáy
  useEffect(() => {
    const c = chatBoxRef.current;
    if (c) c.scrollTop = c.scrollHeight;
  }, [testMsgs]);

  // ===== bước 1 =====
  const nextFromBasic = async () => {
    if (!name.trim()) {
      toast.error("Hãy nhập tên bot.");
      return;
    }
    setSaving(true);
    try {
      await saveBot();
      setStep(2);
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setSaving(false);
    }
  };

  // ===== bước 2 -> 3: chặn nếu thiếu trường bắt buộc, cảnh báo nếu chưa tạo tri thức =====
  const goToTestStep = () => {
    if (intakeMissing.length) {
      toast.error(
        "Hãy điền đủ thông tin bắt buộc trước khi tiếp tục: " +
          intakeMissing.join(", "),
      );
      return;
    }
    if (!intakeGenerated) {
      modal.confirm({
        title: "Chưa tạo kho tri thức",
        content:
          "Bạn chưa bấm \"Tạo tri thức cho bot\" nên bot chưa có dữ liệu để trả lời. Vẫn tiếp tục?",
        okText: "Vẫn tiếp tục",
        cancelText: "Ở lại điền tiếp",
        onOk: () => setStep(3),
      });
      return;
    }
    setStep(3);
  };

  // ===== KB actions =====
  const kbRetryProvision = async () => {
    toast.info("Đang thử lại…");
    try {
      const s = await api<ProvisionStatus>("POST", `/bots/${botId}/provision-retry`);
      setProvision(s.status);
      setProvError(s.error ?? null);
      setKbReady(s.kb_ready);
      setAppReady(s.app_ready);
      await refreshProvision();
      if (s.kb_ready) toast.success("Kho tri thức đã sẵn sàng!");
      else toast.error(s.error || "Chưa thành công, thử lại sau.");
    } catch (e) {
      toast.error((e as Error).message);
    }
  };

  const kbAddText = async () => {
    const title = textTitle.trim() || "Nội dung dán";
    const text = textBody.trim();
    if (!text) {
      toast.error("Hãy dán nội dung.");
      return;
    }
    setTextBusy(true);
    try {
      await api("POST", `/bots/${botId}/knowledge/text`, { title, text });
      toast.success("Đã thêm, đang xử lý dữ liệu…");
      setTextTitle("");
      setTextBody("");
      await refreshKBDocs();
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setTextBusy(false);
    }
  };

  const uploadProps: UploadProps = {
    multiple: false,
    showUploadList: false,
    accept: ".pdf,.doc,.docx,.txt,.md,.markdown,.csv,.xlsx,.xls,.html,.htm",
    customRequest: async ({ file, onSuccess, onError }) => {
      const fd = new FormData();
      fd.append("file", file as File);
      toast.info("Đang tải lên…");
      try {
        await apiUpload(`/bots/${botId}/knowledge/file`, fd);
        toast.success("Đã tải lên, đang xử lý dữ liệu…");
        onSuccess?.({});
        await refreshKBDocs();
      } catch (e) {
        toast.error((e as Error).message);
        onError?.(e as Error);
      }
    },
  };

  const setQa = (i: number, key: "q" | "a", v: string) => {
    setQaDraft((prev) => prev.map((p, idx) => (idx === i ? { ...p, [key]: v } : p)));
  };
  const qaAdd = () => setQaDraft((prev) => [...prev, { q: "", a: "" }]);
  const doQaRemove = (i: number) =>
    setQaDraft((prev) => {
      const next = prev.filter((_, idx) => idx !== i);
      return next.length ? next : [{ q: "", a: "" }];
    });
  const qaRemove = (i: number) => {
    const p = qaDraft[i];
    // Cặp trống thì xoá luôn; có nội dung thì hỏi xác nhận để tránh xoá nhầm.
    if (!p || (!p.q.trim() && !p.a.trim())) {
      doQaRemove(i);
      return;
    }
    modal.confirm({
      title: "Xóa cặp hỏi đáp?",
      content: "Cặp Hỏi – Đáp này sẽ bị xóa khỏi danh sách.",
      okText: "Xóa",
      cancelText: "Hủy",
      okButtonProps: { danger: true },
      onOk: () => doQaRemove(i),
    });
  };
  const kbSaveQA = async () => {
    const pairs = qaDraft.filter((p) => p.q.trim() || p.a.trim());
    if (!pairs.length) {
      toast.error("Chưa có cặp Hỏi – Đáp nào.");
      return;
    }
    setQaBusy(true);
    try {
      await api("POST", `/bots/${botId}/knowledge/qa`, { pairs });
      toast.success("Đã lưu hỏi đáp, đang xử lý dữ liệu…");
      setQaDraft([{ q: "", a: "" }]);
      await refreshKBDocs();
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setQaBusy(false);
    }
  };

  const kbDeleteDoc = (doc: KnowledgeDoc) => {
    modal.confirm({
      title: "Xóa tài liệu khỏi kho tri thức?",
      content: `${doc.title} sẽ không còn được dùng để bot học và trả lời.`,
      okText: "Xóa tài liệu",
      cancelText: "Hủy",
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          await api("DELETE", `/bots/${botId}/knowledge/${doc.id}`);
          toast.success("Đã xóa.");
          await refreshKBDocs();
        } catch (e) {
          toast.error((e as Error).message);
          throw e;
        }
      },
    });
  };

  const kbHitTest = async () => {
    if (!hitQuery.trim()) return;
    setHitLoading(true);
    setHitRecords(null);
    try {
      const r = await api<HitTestOut>("POST", `/bots/${botId}/knowledge/hit-test`, {
        query: hitQuery.trim(),
      });
      setHitRecords(r.records || []);
    } catch (e) {
      toast.error((e as Error).message);
      setHitRecords([]);
    } finally {
      setHitLoading(false);
    }
  };

  // ===== chat thử =====
  const sendTest = async () => {
    const text = chatInput.trim();
    if (!text) return;
    setTestMsgs((prev) => [...prev, { role: "user", text }]);
    setChatInput("");
    setChatSending(true);
    try {
      const r = await api<TestChatOut>("POST", `/bots/${botId}/test-chat`, {
        message: text,
        conversation_id: testConv,
      });
      if (r.conversation_id) setTestConv(r.conversation_id);
      setTestMsgs((prev) => [...prev, { role: "bot", text: r.answer || "(không có trả lời)" }]);
    } catch (e) {
      setTestMsgs((prev) => [...prev, { role: "bot", text: (e as Error).message }]);
    } finally {
      setChatSending(false);
    }
  };

  // ===== Telegram =====
  const connectTelegram = async () => {
    if (!botId || !telegramToken.trim()) {
      toast.error("Vui lòng nhập Bot Token từ BotFather.");
      return;
    }
    setTelegramBusy(true);
    try {
      const link = await api<TelegramLink>("POST", `/bots/${botId}/telegram/connect`, {
        token: telegramToken.trim(),
      });
      setTelegramLink(link);
      setTelegramToken("");
      toast.success(`Đã kết nối Telegram${link.bot_username ? ` (@${link.bot_username})` : ""}.`);
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setTelegramBusy(false);
    }
  };

  if (loadingBot) {
    return (
      <Card>
        <PageSkeleton rows={6} />
      </Card>
    );
  }

  const kbDocColumns: ColumnsType<KnowledgeDoc> = [
    {
      title: "Tài liệu",
      render: (_, d) => (
        <Space className="t3-wizard-doc">
          <span className="t3-detail-entity-icon">
            <FileTextOutlined />
          </span>
          <div>
            <Typography.Text strong>{d.title}</Typography.Text>
            <Typography.Text type="secondary">
              {KB_DOC_TYPE_LABEL[d.source_type] || d.source_type}
            </Typography.Text>
          </div>
        </Space>
      ),
    },
    {
      title: "Trạng thái",
      width: 130,
      render: (_, d) => {
        const st = KB_STATUS[d.status] ?? KB_STATUS.queued;
        return <Tag color={st.color}>{st.label}</Tag>;
      },
    },
    {
      title: "Thao tác",
      width: 100,
      align: "right",
      render: (_, d) => (
        <Button size="small" danger icon={<DeleteOutlined />} onClick={() => kbDeleteDoc(d)}>
          Xóa
        </Button>
      ),
    },
  ];

  return (
    <div className="t3-wizard-page">
      <div className="t3-page-heading t3-wizard-heading">
        <div>
          <Typography.Title level={3}>
            {id ? "Chỉnh sửa bot" : "Tạo bot mới"}
          </Typography.Title>
          <Typography.Text type="secondary">
            Hoàn thiện cấu hình theo từng bước và kiểm tra trước khi vận hành.
          </Typography.Text>
        </div>
        <Button
          icon={<ArrowLeftOutlined />}
          onClick={() => navigate(id ? `/bots/${id}` : "/")}
        >
          {!isMobile && "Quay lại"}
        </Button>
      </div>

      <Card className="t3-wizard-card">
      <Steps
        current={step - 1}
        items={[
          { title: "Cơ bản" },
          { title: "Tài liệu" },
          { title: "Chat thử" },
          { title: "Telegram" },
        ]}
        responsive
        className="t3-wizard-steps"
      />

      {/* ===== Bước 1 ===== */}
      {step === 1 && (
        <section className="t3-wizard-step-content">
          <div className="t3-wizard-step-heading">
            <span><RobotOutlined /></span>
            <div>
              <Typography.Title level={4}>Thông tin cơ bản</Typography.Title>
              <Typography.Text type="secondary">
                Đặt tên và chọn phong cách trả lời cho bot.
              </Typography.Text>
            </div>
          </div>

          <div className="t3-wizard-form">
            <label className="t3-wizard-field">
              <span className="t3-wizard-field-label">Tên bot</span>
              <Input
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Ví dụ: Trợ lý Cửa hàng ABC"
              />
            </label>

            <div className="t3-wizard-field">
              <span className="t3-wizard-field-label">Phong cách trả lời</span>
              <span className="t3-wizard-field-hint">
                Chọn phong cách gần nhất với cách thương hiệu trò chuyện cùng khách hàng.
              </span>
              <div className="t3-tone-grid">
                {TONES.map((t) => (
                  <button
                    type="button"
                    key={t.key}
                    className={"tone-card" + (tone === t.key ? " selected" : "")}
                    onClick={() => setTone(t.key)}
                    aria-pressed={tone === t.key}
                  >
                    <span className="tone-card-head">
                      <span className="emoji">{t.emoji}</span>
                      <span className="name">{t.name}</span>
                    </span>
                    <span className="desc">{t.desc}</span>
                    <span className="tone-sample">{t.sample}</span>
                  </button>
                ))}
              </div>
            </div>

            <label className="t3-wizard-field">
              <span className="t3-wizard-field-label">Tên / xưng hô của trợ lý</span>
              <span className="t3-wizard-field-hint">
                Cách trợ lý tự xưng và gọi khách (không bắt buộc).
              </span>
              <Input
                value={shop.persona || ""}
                onChange={(e) => setShop((s) => ({ ...s, persona: e.target.value }))}
                placeholder="VD: em Lotus, shop xưng 'em' gọi khách 'mình'"
              />
            </label>
          </div>

          <div className="t3-wizard-actions">
            <Button onClick={() => navigate("/")}>Hủy</Button>
            <Button
              type="primary"
              icon={<ArrowRightOutlined />}
              iconPosition="end"
              loading={saving}
              onClick={nextFromBasic}
            >
              {saving ? "Đang thiết lập bot" : "Tiếp tục"}
            </Button>
          </div>
        </section>
      )}

      {/* ===== Bước 2: KB ===== */}
      {step === 2 && (
        <section className="t3-wizard-step-content">
          <div className="t3-wizard-step-heading">
            <span><FileTextOutlined /></span>
            <div>
              <Typography.Title level={4}>Kho tri thức</Typography.Title>
              <Typography.Text type="secondary">
                Trả lời vài câu hỏi để hệ thống tự soạn kho tri thức cho bot.
              </Typography.Text>
            </div>
          </div>

          {!kbReady &&
            (provision === "error" ? (
              <Alert
                type="error"
                showIcon
                message={
                  <span>
                    Chưa tạo được kho tri thức.{provError ? " " + provError : ""}{" "}
                    <Button size="small" onClick={kbRetryProvision}>
                      Thử lại
                    </Button>
                  </span>
                }
              />
            ) : (
              <Alert
                type="info"
                showIcon
                message="Đang thiết lập kho tri thức"
              />
            ))}

          {botId && (
            <>
              <div style={{ display: "flex", justifyContent: "flex-end" }}>
                <Button
                  type="text"
                  size="small"
                  icon={showIntake ? <EyeInvisibleOutlined /> : <EyeOutlined />}
                  onClick={() => setShowIntake((v) => !v)}
                >
                  {showIntake ? "Ẩn phỏng vấn tri thức" : "Hiện phỏng vấn tri thức"}
                </Button>
              </div>
              {/* Giữ mount khi ẩn để không ngắt autosave/poll đang chạy. */}
              <div style={{ display: showIntake ? "block" : "none" }}>
                <IntakeWizard
                  botId={botId}
                  onGenerated={() => void kbDocsQuery.refetch()}
                  onValidityChange={handleIntakeValidity}
                />
              </div>
            </>
          )}

          <Collapse
            ghost
            className="t3-wizard-advanced-kb"
            items={[
              {
                key: "manual",
                label: "Tự nạp tài liệu thủ công (tệp / dán nội dung / Hỏi–Đáp) — nâng cao",
                children: (
                  <>
          <Tabs
            activeKey={kbTab}
            onChange={setKbTab}
            items={[
              {
                key: "file",
                label: "Tải tệp",
                children: (
                  <Upload.Dragger {...uploadProps}>
                    <p className="ant-upload-drag-icon">
                      <InboxOutlined />
                    </p>
                    <p className="ant-upload-text">Kéo-thả tệp vào đây, hoặc bấm để chọn</p>
                    <p className="ant-upload-hint">
                      PDF, Word, Excel, TXT, CSV, Markdown… (tối đa 15MB)
                    </p>
                  </Upload.Dragger>
                ),
              },
              {
                key: "text",
                label: "Dán nội dung",
                children: (
                  <div className="t3-wizard-form is-compact">
                    <label className="t3-wizard-field">
                      <span className="t3-wizard-field-label">Tiêu đề</span>
                      <Input
                        value={textTitle}
                        onChange={(e) => setTextTitle(e.target.value)}
                        placeholder="Ví dụ: Giới thiệu cửa hàng, Chính sách đổi trả..."
                      />
                    </label>
                    <label className="t3-wizard-field">
                      <span className="t3-wizard-field-label">Nội dung</span>
                      <Input.TextArea
                        value={textBody}
                        onChange={(e) => setTextBody(e.target.value)}
                        placeholder="Dán nội dung bạn muốn bot sử dụng..."
                        autoSize={{ minRows: 5 }}
                      />
                    </label>
                    <Button type="primary" loading={textBusy} onClick={kbAddText}>
                      Thêm vào kho tri thức
                    </Button>
                  </div>
                ),
              },
              {
                key: "qa",
                label: "Câu hỏi – Đáp",
                children: (
                  <>
                    <Typography.Paragraph type="secondary">
                      Mỗi cặp Hỏi – Đáp giúp bot trả lời chính xác hơn. VD: "Ship bao lâu?" → "2-3
                      ngày".
                    </Typography.Paragraph>
                    <Space direction="vertical" style={{ width: "100%" }}>
                      {qaDraft.map((p, i) => (
                        <Space.Compact key={i} block className="t3-qa-row">
                          <Input
                            value={p.q}
                            onChange={(e) => setQa(i, "q", e.target.value)}
                            placeholder="Khách hỏi…"
                          />
                          <Input
                            value={p.a}
                            onChange={(e) => setQa(i, "a", e.target.value)}
                            placeholder="Bot trả lời…"
                          />
                          <Button
                            danger
                            icon={<DeleteOutlined />}
                            onClick={() => qaRemove(i)}
                            aria-label="Xóa cặp hỏi đáp"
                          />
                        </Space.Compact>
                      ))}
                    </Space>
                    <div className="t3-inline-actions">
                      <Button icon={<PlusOutlined />} onClick={qaAdd}>Thêm cặp</Button>
                      <Button type="primary" loading={qaBusy} onClick={kbSaveQA}>
                        Lưu vào kho tri thức
                      </Button>
                    </div>
                  </>
                ),
              },
            ]}
          />

          <Typography.Title level={5} className="t3-wizard-subtitle">
            Tài liệu đã thêm
          </Typography.Title>
          <Table
            rowKey="id"
            dataSource={kbDocs}
            columns={kbDocColumns}
            loading={kbDocsQuery.isFetching}
            pagination={false}
            size="small"
            locale={{ emptyText: <EmptyState description="Chưa có tài liệu nào. Thêm ở trên nhé!" /> }}
          />

          <Collapse
            ghost
            className="t3-hit-test"
            items={[
              {
                key: "hit",
                label: "Kiểm tra tra cứu",
                children: (
                  <>
                    <Space.Compact style={{ width: "100%" }}>
                      <Input
                        value={hitQuery}
                        onChange={(e) => setHitQuery(e.target.value)}
                        onPressEnter={kbHitTest}
                        placeholder="VD: Ship bao lâu?"
                      />
                      <Button loading={hitLoading} onClick={kbHitTest}>
                        Tra cứu
                      </Button>
                    </Space.Compact>
                    {hitRecords != null &&
                      (hitRecords.length ? (
                        hitRecords.map((x, i) => (
                          <div key={i} className="t3-hit-result">
                            {(x.content || "").slice(0, 400)}
                            {x.score != null && (
                              <div className="t3-hit-score">
                                độ khớp: {x.score.toFixed(3)}
                              </div>
                            )}
                          </div>
                        ))
                      ) : (
                        <div className="t3-hit-empty">
                          <EmptyState description="Không tìm thấy đoạn nào khớp. Thử thêm tài liệu hoặc đợi bot học xong." />
                        </div>
                      ))}
                  </>
                ),
              },
            ]}
          />
                  </>
                ),
              },
            ]}
          />

          <div className="t3-wizard-actions">
            <Button icon={<ArrowLeftOutlined />} onClick={() => setStep(1)}>Quay lại</Button>
            <Button type="primary" icon={<ArrowRightOutlined />} iconPosition="end" onClick={goToTestStep}>
              Tiếp tục
            </Button>
          </div>
        </section>
      )}

      {/* ===== Bước 3: Chat thử ===== */}
      {step === 3 && (
        <section className="t3-wizard-step-content">
          <div className="t3-wizard-step-heading">
            <span><MessageOutlined /></span>
            <div>
              <Typography.Title level={4}>Chat thử</Typography.Title>
              <Typography.Text type="secondary">
                Thử trò chuyện để xem bot trả lời thế nào.
              </Typography.Text>
            </div>
          </div>
          {!appReady && (
            <Alert
              type="info"
              showIcon
              message="Bot đang hoàn tất thiết lập"
              description="Câu trả lời hiện tại có thể chưa sử dụng tài liệu vừa tải."
            />
          )}
          <div className="chat-box" ref={chatBoxRef}>
            {testMsgs.length ? (
              testMsgs.map((m, i) => (
                <div key={i} className={"chat-msg " + m.role}>
                  <div className="bubble">{m.text}</div>
                </div>
              ))
            ) : (
              <EmptyState description="Chưa có tin nhắn. Gửi thử một câu nhé!" />
            )}
          </div>
          <Space.Compact block className="t3-chat-composer">
            <Input
              value={chatInput}
              onChange={(e) => setChatInput(e.target.value)}
              onPressEnter={sendTest}
              placeholder="Nhập tin nhắn thử…"
            />
            <Button type="primary" icon={<SendOutlined />} loading={chatSending} onClick={sendTest}>
              {!isMobile && "Gửi"}
            </Button>
          </Space.Compact>
          <div className="t3-wizard-actions">
            <Button icon={<ArrowLeftOutlined />} onClick={() => setStep(2)}>Quay lại</Button>
            <Button type="primary" icon={<ArrowRightOutlined />} iconPosition="end" onClick={() => setStep(4)}>
              Tiếp tục
            </Button>
          </div>
        </section>
      )}

      {/* ===== Bước 4: Telegram ===== */}
      {step === 4 && (
        <section className="t3-wizard-step-content">
          <div className="t3-wizard-step-heading">
            <span><SendOutlined /></span>
            <div>
              <Typography.Title level={4}>Kết nối Telegram</Typography.Title>
              <Typography.Text type="secondary">
                Kết nối Telegram Bot để trợ lý bắt đầu tiếp nhận và trả lời tin nhắn.
              </Typography.Text>
            </div>
          </div>
          {telegramLink ? (
            <div className="t3-telegram-connected">
              <span className="t3-telegram-connect-icon"><CheckOutlined /></span>
              <div>
                <strong>Kết nối thành công</strong>
                <Typography.Text type="secondary">
                  {telegramLink.bot_name || "Telegram Bot"}
                  {telegramLink.bot_username ? ` · @${telegramLink.bot_username}` : ""}
                </Typography.Text>
              </div>
              <Tag color="success">{telegramLink.status === "connected" ? "Đang hoạt động" : telegramLink.status}</Tag>
            </div>
          ) : (
            <div className="t3-telegram-connect-card">
              <div className="t3-telegram-guide">
                <span className="t3-telegram-connect-icon"><SendOutlined /></span>
                <div>
                  <strong>Lấy Bot Token từ @BotFather</strong>
                  <ol>
                    <li>Mở Telegram và tìm <b>@BotFather</b>.</li>
                    <li>Gửi lệnh <code>/newbot</code> và làm theo hướng dẫn.</li>
                    <li>Sao chép token BotFather cung cấp và dán vào bên dưới.</li>
                  </ol>
                </div>
              </div>
              <label className="t3-wizard-field">
                <span className="t3-wizard-field-label">Telegram Bot Token</span>
                <span className="t3-wizard-field-hint">Token được mã hóa trước khi lưu và không hiển thị lại.</span>
                <Input.Password
                  size="large"
                  prefix={<KeyOutlined />}
                  value={telegramToken}
                  onChange={(event) => setTelegramToken(event.target.value)}
                  onPressEnter={() => void connectTelegram()}
                  placeholder="123456789:AA..."
                  autoComplete="off"
                />
              </label>
              <Button type="primary" size="large" icon={<SendOutlined />} loading={telegramBusy} onClick={() => void connectTelegram()}>
                Kết nối Telegram
              </Button>
            </div>
          )}
          <div className="t3-wizard-actions">
            <Button icon={<ArrowLeftOutlined />} onClick={() => setStep(3)}>Quay lại</Button>
            <Space>
              <Button onClick={() => navigate("/")}>Để sau</Button>
              <Button type="primary" icon={<CheckOutlined />} disabled={!telegramLink} onClick={() => navigate(`/bots/${botId}`)}>
                Hoàn tất
              </Button>
            </Space>
          </div>
        </section>
      )}
      </Card>
    </div>
  );
}
