import { useCallback, useEffect, useRef, useState } from "react";
import {
  Alert,
  App as AntApp,
  Button,
  Card,
  Descriptions,
  Grid,
  Input,
  Progress,
  Space,
  Table,
  Tabs,
  Tag,
  Tooltip,
  Typography,
} from "antd";
import type { ColumnsType } from "antd/es/table";
import {
  ArrowLeftOutlined,
  BookOutlined,
  ClockCircleOutlined,
  DeleteOutlined,
  DisconnectOutlined,
  EditOutlined,
  EnvironmentOutlined,
  FacebookFilled,
  GlobalOutlined,
  MessageFilled,
  SoundOutlined,
  PauseCircleOutlined,
  PhoneOutlined,
  PlayCircleOutlined,
  ProfileOutlined,
  ReloadOutlined,
  RobotOutlined,
  SendOutlined,
  ShopOutlined,
} from "@ant-design/icons";
import { useNavigate, useParams } from "react-router-dom";
import { api } from "../api/client";
import type {
  Bot,
  Fanpage,
  FbOAuthUrl,
  KnowledgeDoc,
  ProvisionStatus,
  ShopInfo,
  TelegramLink,
  TestChatOut,
  ZaloOa,
  ZaloOAuthUrl,
} from "../api/types";
import { toast } from "../lib/toast";
import { nfmt } from "../lib/format";
import { KB_STATUS, toneName } from "../lib/constants";
import { BotStatusTag } from "../components/StatusTag";
import { EmptyState, ErrorState, PageSkeleton } from "../components/StateViews";
import IntakeWizard from "../components/IntakeWizard";
import ReplyScheduleCard from "../components/ReplyScheduleCard";

const PROVISION_LABEL: Record<string, { label: string; color: string }> = {
  ready: { label: "Sẵn sàng", color: "success" },
  kb_ready: { label: "Đang thiết lập bot", color: "processing" },
  provisioning: { label: "Đang thiết lập", color: "processing" },
  pending: { label: "Chờ thiết lập", color: "default" },
  error: { label: "Thiết lập lỗi", color: "error" },
};

function TelegramIcon() {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      viewBox="0 0 24 24"
      width="1.5em"
      height="1.5em"
      fill="currentColor"
      style={{ verticalAlign: "-0.125em" }}
    >
      <path d="M9.78 18.65l.28-4.23 7.68-6.92c.34-.3-.07-.45-.52-.18L7.74 13.3l-4.1-1.28c-.88-.25-.89-.86.2-1.3l15.97-6.16c.73-.33 1.43.18 1.15 1.3l-2.72 12.8c-.19.91-.74 1.13-1.5.71l-4.14-3.06-2 1.93c-.23.23-.42.42-.82.42z" />
    </svg>
  );
}


export default function BotDetail() {
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const { modal } = AntApp.useApp();
  const screens = Grid.useBreakpoint();
  const isMobile = screens.md === false;
  const [bot, setBot] = useState<Bot | null>(null);
  const [fanpages, setFanpages] = useState<Fanpage[]>([]);
  const [zaloOas, setZaloOas] = useState<ZaloOa[]>([]);
  const [telegramLink, setTelegramLink] = useState<TelegramLink | null>(null);
  const [telegramToken, setTelegramToken] = useState("");
  const [telegramSaving, setTelegramSaving] = useState(false);
  const [showTelegramConnectForm, setShowTelegramConnectForm] = useState(false);
  const [docs, setDocs] = useState<KnowledgeDoc[]>([]);
  const [loading, setLoading] = useState(true);
  const [updating, setUpdating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [reprovisioning, setReprovisioning] = useState(false);

  // ---- chat thử ----
  const [testMsgs, setTestMsgs] = useState<
    { role: "user" | "bot"; text: string; imageUrls?: string[] }[]
  >([]);
  const [testConv, setTestConv] = useState<string | null>(null);
  const [chatInput, setChatInput] = useState("");
  const [chatSending, setChatSending] = useState(false);
  const chatBoxRef = useRef<HTMLDivElement>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [botData, pageData, zaloData, knowledgeData, telegramData] =
        await Promise.all([
          api<Bot>("GET", `/bots/${id}`),
          api<Fanpage[]>("GET", `/bots/${id}/fanpages`),
          api<ZaloOa[]>("GET", `/zalo/oauth/oas?bot_id=${id}`).catch(
            () => [] as ZaloOa[],
          ),
          api<KnowledgeDoc[]>("GET", `/bots/${id}/knowledge`).catch(
            () => [] as KnowledgeDoc[],
          ),
          api<TelegramLink | null>("GET", `/bots/${id}/telegram`),
        ]);
      setBot(botData);
      setFanpages(pageData);
      setZaloOas(zaloData);
      setDocs(knowledgeData);
      setTelegramLink(telegramData);
    } catch (caught) {
      const message = (caught as Error).message;
      setError(message);
      toast.error(message);
    } finally {
      setLoading(false);
    }
  }, [id]);

  useEffect(() => {
    void load();
  }, [load]);

  // cuộn khung chat thử xuống đáy khi có tin nhắn mới
  useEffect(() => {
    const c = chatBoxRef.current;
    if (c) c.scrollTop = c.scrollHeight;
  }, [testMsgs]);

  const toggleStatus = async () => {
    if (!bot) return;
    setUpdating(true);
    try {
      await api("PATCH", `/bots/${id}/status`, {
        status: bot.status === "active" ? "paused" : "active",
      });
      await load();
    } catch (caught) {
      toast.error((caught as Error).message);
    } finally {
      setUpdating(false);
    }
  };

  const unlinkFanpage = (fanpage: Fanpage) => {
    modal.confirm({
      title: "Gỡ Fanpage khỏi bot?",
      content: `${fanpage.fb_page_name || "Fanpage này"
        } sẽ ngừng sử dụng bot hiện tại để trả lời tin nhắn.`,
      okText: "Gỡ Fanpage",
      cancelText: "Hủy",
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          await api("DELETE", `/bots/${id}/fanpages/${fanpage.id}`);
          toast.success("Đã gỡ Fanpage.");
          await load();
        } catch (caught) {
          toast.error((caught as Error).message);
          throw caught;
        }
      },
    });
  };

  const unlinkZaloOa = (oa: ZaloOa) => {
    modal.confirm({
      title: "Gỡ Zalo OA khỏi bot?",
      content: `${oa.oa_name || "Official Account này"
        } sẽ ngừng sử dụng bot hiện tại để trả lời tin nhắn.`,
      okText: "Gỡ OA",
      cancelText: "Hủy",
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          await api("DELETE", `/zalo/oauth/oas/${oa.id}`);
          toast.success("Đã gỡ Zalo OA.");
          await load();
        } catch (caught) {
          toast.error((caught as Error).message);
          throw caught;
        }
      },
    });
  };

  const deleteBot = () => {
    modal.confirm({
      title: "Xóa bot?",
      content:
        "Bot, cấu hình liên quan và dữ liệu kết nối sẽ bị xóa vĩnh viễn. Thao tác này không thể hoàn tác.",
      okText: "Xóa bot",
      cancelText: "Hủy",
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          await api("DELETE", `/bots/${id}`);
          toast.success("Đã xóa bot.");
          navigate("/");
        } catch (caught) {
          toast.error((caught as Error).message);
          throw caught;
        }
      },
    });
  };

  const connectFacebook = async () => {
    try {
      const result = await api<FbOAuthUrl>(
        "GET",
        `/facebook/oauth/url?bot_id=${id}`,
      );
      window.location.href = result.authorize_url;
    } catch (caught) {
      toast.error((caught as Error).message);
    }
  };

  const connectZalo = async () => {
    try {
      const result = await api<ZaloOAuthUrl>(
        "GET",
        `/zalo/oauth/url?bot_id=${id}`,
      );
      window.location.href = result.authorize_url;
    } catch (caught) {
      toast.error((caught as Error).message);
    }
  };

  const connectTelegram = async () => {
    const token = telegramToken.trim();
    if (!token) {
      toast.error("Vui lòng nhập token Telegram bot.");
      return;
    }
    setTelegramSaving(true);
    try {
      const link = await api<TelegramLink>(
        "POST",
        `/bots/${id}/telegram/connect`,
        { token },
      );
      setTelegramLink(link);
      setTelegramToken("");
      setShowTelegramConnectForm(false);
      toast.success("Đã kết nối Telegram bot.");
    } catch (caught) {
      toast.error((caught as Error).message);
    } finally {
      setTelegramSaving(false);
    }
  };

  const reconnectTelegram = async () => {
    setTelegramSaving(true);
    try {
      const link = await api<TelegramLink>(
        "POST",
        `/bots/${id}/telegram/reconnect`,
      );
      setTelegramLink(link);
      toast.success("Đã đăng ký lại webhook Telegram.");
    } catch (caught) {
      toast.error((caught as Error).message);
    } finally {
      setTelegramSaving(false);
    }
  };

  const disconnectTelegram = () => {
    modal.confirm({
      title: "Ngắt kết nối Telegram bot?",
      content: "Bot Telegram sẽ ngừng gửi tin nhắn đến chatbot này.",
      okText: "Ngắt kết nối",
      cancelText: "Hủy",
      okButtonProps: { danger: true },
      onOk: async () => {
        await api("DELETE", `/bots/${id}/telegram`);
        setTelegramLink(null);
        setShowTelegramConnectForm(false);
        toast.success("Đã ngắt kết nối Telegram bot.");
      },
    });
  };

  const reprovision = async () => {
    setReprovisioning(true);
    try {
      const result = await api<ProvisionStatus>(
        "POST",
        `/bots/${id}/provision-retry`,
      );
      if (result.app_ready) {
        toast.success("Đã thiết lập bot thành công.");
      } else if (result.kb_ready) {
        toast.success("Kho tri thức đã sẵn sàng.");
      } else {
        toast.error(result.error || "Chưa thể thiết lập bot, vui lòng thử lại sau.");
      }
      await load();
    } catch (caught) {
      toast.error((caught as Error).message);
    } finally {
      setReprovisioning(false);
    }
  };

  const sendTest = async () => {
    const text = chatInput.trim();
    if (!text) return;
    setTestMsgs((prev) => [...prev, { role: "user", text }]);
    setChatInput("");
    setChatSending(true);
    try {
      const result = await api<TestChatOut>("POST", `/bots/${id}/test-chat`, {
        message: text,
        conversation_id: testConv,
      });
      if (result.conversation_id) setTestConv(result.conversation_id);
      setTestMsgs((prev) => [
        ...prev,
        {
          role: "bot",
          text: result.answer || "(không có trả lời)",
          imageUrls: result.image_urls?.length
            ? result.image_urls
            : result.image_url
              ? [result.image_url]
              : undefined,
        },
      ]);
    } catch {
      setTestMsgs((prev) => [
        ...prev,
        { role: "bot", text: "Lỗi" },
      ]);
    } finally {
      setChatSending(false);
    }
  };

  const resetTestChat = () => {
    setTestMsgs([]);
    setTestConv(null);
  };

  if (loading) {
    return (
      <Card className="t3-detail-loading">
        <PageSkeleton avatar rows={6} />
      </Card>
    );
  }

  if (error || !bot) {
    return (
      <ErrorState
        title="Không tải được bot"
        subTitle={error || "Bot không tồn tại hoặc bạn không có quyền xem."}
        extra={
          <Space>
            <Button type="primary" onClick={() => void load()}>
              Thử lại
            </Button>
            <Button onClick={() => navigate("/")}>Về danh sách</Button>
          </Space>
        }
      />
    );
  }

  const shop: ShopInfo = bot.shop_info || {};
  const provision =
    PROVISION_LABEL[bot.provision_status || "pending"] ??
    PROVISION_LABEL.pending;
  const completedDocs = docs.filter((doc) => doc.status === "completed").length;
  const knowledgePercent = docs.length
    ? Math.round((completedDocs / docs.length) * 100)
    : 0;

  const telegramColumns: ColumnsType<TelegramLink> = [
    {
      title: "Bot Telegram",
      render: (_, link) => (
        <div className="t3-detail-entity">
          <span className="t3-detail-entity-icon is-telegram">
            <SendOutlined />
          </span>
          <div>
            <Typography.Text strong>
              {link.bot_name || "Telegram bot"}
            </Typography.Text>
            <Typography.Text type="secondary">
              {link.bot_username
                ? `@${link.bot_username}`
                : `ID: ${link.telegram_bot_id}`}
            </Typography.Text>
          </div>
        </div>
      ),
    },
    {
      title: "Thao tác",
      width: 112,
      align: "right",
      render: () => (
        <Space size={4}>
          <Tooltip title="Đăng ký lại webhook">
            <Button
              size="small"
              className="t3-icon-action"
              icon={<ReloadOutlined />}
              loading={telegramSaving}
              onClick={() => void reconnectTelegram()}
              aria-label="Đăng ký lại webhook Telegram"
            />
          </Tooltip>
          <Tooltip title="Ngắt kết nối">
            <Button
              size="small"
              className="t3-icon-action is-danger"
              icon={<DisconnectOutlined />}
              disabled={telegramSaving}
              onClick={disconnectTelegram}
              aria-label="Ngắt kết nối Telegram"
            />
          </Tooltip>
        </Space>
      ),
    },
  ];

  const fanpageColumns: ColumnsType<Fanpage> = [
    {
      title: "Fanpage",
      render: (_, fanpage) => (
        <div className="t3-detail-entity">
          <span className="t3-detail-entity-icon is-facebook">
            <FacebookFilled />
          </span>
          <div>
            <Typography.Text strong>
              {fanpage.fb_page_name || "Fanpage chưa đặt tên"}
            </Typography.Text>
            <Typography.Text type="secondary">
              {fanpage.fb_page_id}
            </Typography.Text>
          </div>
        </div>
      ),
    },
    {
      title: "Thao tác",
      width: 96,
      align: "right",
      render: (_, fanpage) => (
        <Tooltip title="Gỡ Fanpage">
          <Button
            size="small"
            className="t3-icon-action is-danger"
            icon={<DisconnectOutlined />}
            onClick={() => unlinkFanpage(fanpage)}
            aria-label={`Gỡ ${fanpage.fb_page_name || "Fanpage"}`}
          />
        </Tooltip>
      ),
    },
  ];

  const zaloColumns: ColumnsType<ZaloOa> = [
    {
      title: "Official Account",
      render: (_, oa) => (
        <div className="t3-detail-entity">
          <span className="t3-detail-entity-icon is-zalo">
            <MessageFilled />
          </span>
          <div>
            <Typography.Text strong>
              {oa.oa_name || "OA chưa đặt tên"}
            </Typography.Text>
            <Typography.Text type="secondary">{oa.oa_id}</Typography.Text>
          </div>
        </div>
      ),
    },
    {
      title: "Thao tác",
      width: 96,
      align: "right",
      render: (_, oa) => (
        <Tooltip title="Gỡ Zalo OA">
          <Button
            size="small"
            className="t3-icon-action is-danger"
            icon={<DisconnectOutlined />}
            onClick={() => unlinkZaloOa(oa)}
            aria-label={`Gỡ ${oa.oa_name || "Zalo OA"}`}
          />
        </Tooltip>
      ),
    },
  ];

  return (
    <div className="t3-bot-detail-page">
      <div className="t3-detail-header">
        <div className="t3-detail-title">
          <Button
            className="t3-detail-back"
            icon={<ArrowLeftOutlined />}
            onClick={() => navigate("/")}
            aria-label="Quay lại danh sách bot"
          />
          <span className="t3-bot-detail-mark">
            <RobotOutlined />
          </span>
          <div>
            <div className="t3-detail-title-line">
              <Typography.Title level={3}>{bot.name}</Typography.Title>
              <BotStatusTag status={bot.status} />
            </div>
            <Typography.Text type="secondary">
              {bot.industry || "Chưa cập nhật ngành nghề"}
            </Typography.Text>
          </div>
        </div>

        <Space wrap className="t3-detail-actions">
          <Button
            icon={<EditOutlined />}
            onClick={() => navigate(`/bots/${id}/edit`)}
          >
            {!isMobile && "Sửa cấu hình"}
          </Button>
          <Button
            type={bot.status === "active" ? "default" : "primary"}
            icon={
              bot.status === "active" ? (
                <PauseCircleOutlined />
              ) : (
                <PlayCircleOutlined />
              )
            }
            loading={updating}
            onClick={() => void toggleStatus()}
          >
            {!isMobile && (bot.status === "active" ? "Tạm dừng" : "Bật bot")}
          </Button>
          <Tooltip title="Xóa bot">
            <Button
              danger
              icon={<DeleteOutlined />}
              onClick={deleteBot}
              aria-label="Xóa bot"
            />
          </Tooltip>
        </Space>
      </div>

      <Tabs
        defaultActiveKey="test"
        size="large"
        className="t3-bot-detail-tabs"
        items={[
          {
            key: "test",
            label: (
              <span>
                <SendOutlined /> Chat thử
              </span>
            ),
            children: (
              <Card className="t3-detail-card t3-test-chat-card">
                <div className="t3-detail-card-heading">
                  <div>
                    <Typography.Title level={4}>Chat thử</Typography.Title>
                    <Typography.Text type="secondary">
                      Thử trò chuyện để xem bot trả lời thế nào.
                    </Typography.Text>
                  </div>
                  {testMsgs.length > 0 && (
                    <Button
                      size="small"
                      icon={<ReloadOutlined />}
                      onClick={resetTestChat}
                    >
                      Hội thoại mới
                    </Button>
                  )}
                </div>

                {bot.provision_status !== "ready" && (
                  <Alert
                    type="info"
                    showIcon
                    className="t3-detail-alert"
                    message="Bot đang hoàn tất thiết lập"
                    description="Câu trả lời hiện tại có thể chưa sử dụng tài liệu vừa cập nhật."
                  />
                )}

                <div className="chat-box" ref={chatBoxRef}>
                  {testMsgs.length ? (
                    testMsgs.map((m, i) => (
                      <div key={i} className={"chat-msg " + m.role}>
                        <div className="bubble">
                          {m.text}
                          {m.imageUrls && m.imageUrls.length > 0 && (
                            <div className="t3-chat-images">
                              {m.imageUrls.slice(0, 3).map((url, j) => (
                                <img key={j} src={url} alt="Ảnh sản phẩm" />
                              ))}
                            </div>
                          )}
                        </div>
                      </div>
                    ))
                  ) : (
                    <EmptyState description="Chưa có tin nhắn. Hãy bắt đầu bằng một câu hỏi." />
                  )}
                </div>

                <Space.Compact block className="t3-chat-composer">
                  <Input
                    value={chatInput}
                    onChange={(e) => setChatInput(e.target.value)}
                    onPressEnter={sendTest}
                    placeholder="Nhập tin nhắn cho bot…"
                    disabled={chatSending}
                    aria-label="Tin nhắn chat thử"
                  />
                  <Button
                    type="primary"
                    icon={<SendOutlined />}
                    loading={chatSending}
                    disabled={!chatInput.trim()}
                    onClick={sendTest}
                  >
                    {!isMobile && "Gửi"}
                  </Button>
                </Space.Compact>
              </Card>
            ),
          },
          {
            key: "overview",
            label: (
              <span>
                <ProfileOutlined /> Cơ bản
              </span>
            ),
            children: (
              <Card className="t3-detail-card">
                <div className="t3-detail-card-heading">
                  <div>
                    <Typography.Title level={4}>Cấu hình bot</Typography.Title>
                    <Typography.Text type="secondary">
                      Thông tin cơ sở và phong cách vận hành hiện tại.
                    </Typography.Text>
                  </div>
                  <Button
                    icon={<EditOutlined />}
                    onClick={() => navigate(`/bots/${id}/edit`)}
                  >
                    {!isMobile && "Chỉnh sửa cấu hình"}
                  </Button>
                </div>
                <Descriptions column={{ xs: 1, sm: 2 }} size="small">
                  <Descriptions.Item label={<><ShopOutlined /> Ngành nghề</>}>
                    {bot.industry || "Chưa cập nhật"}
                  </Descriptions.Item>
                  <Descriptions.Item label={<><SoundOutlined /> Giọng văn</>}>
                    {toneName(bot.tone)}
                  </Descriptions.Item>
                  <Descriptions.Item label={<><PhoneOutlined /> Điện thoại</>}>
                    {shop.phone || "Chưa cập nhật"}
                  </Descriptions.Item>
                  <Descriptions.Item label={<><EnvironmentOutlined /> Địa chỉ</>}>
                    {shop.address || "Chưa cập nhật"}
                  </Descriptions.Item>
                  <Descriptions.Item label={<><GlobalOutlined /> Website</>}>
                    {shop.website || "Chưa cập nhật"}
                  </Descriptions.Item>
                  <Descriptions.Item label={<><ClockCircleOutlined /> Giờ hoạt động</>}>
                    {shop.hours || "Chưa cập nhật"}
                  </Descriptions.Item>
                </Descriptions>
              </Card>
            ),
          },
          {
            key: "knowledge",
            label: (
              <span>
                <BookOutlined /> Tài liệu
              </span>
            ),
            children: (
              <div className="t3-tab-stack">
                <IntakeWizard botId={id} onGenerated={() => void load()} />

                <Card className="t3-detail-card">
                  <div className="t3-detail-card-heading">
                    <div>
                      <Typography.Title level={4}>Bot và kho tri thức</Typography.Title>
                      <Typography.Text type="secondary">
                        Theo dõi quá trình thiết lập bot và xử lý tài liệu.
                      </Typography.Text>
                    </div>
                    <Space direction="vertical" align="end" size="middle">
                      <Tag color={provision.color}>{provision.label}</Tag>
                      <Button
                        size="small"
                        icon={<BookOutlined />}
                        onClick={() => navigate(`/bots/${id}/knowledge`)}
                      >
                        Quản lý kho tri thức
                      </Button>
                    </Space>
                  </div>

                  {bot.provision_status === "error" && (
                    <Alert
                      type="error"
                      showIcon
                      message="Không thể thiết lập bot"
                      description="Bot đang dùng cấu hình mặc định tạm thời. Hãy thử thiết lập lại."
                    />
                  )}

                  <div className="t3-knowledge-progress">
                    <div>
                      <Typography.Text strong>Tiến độ tài liệu</Typography.Text>
                      <Typography.Text type="secondary">
                        {completedDocs} trong {docs.length} tài liệu đã sẵn sàng
                      </Typography.Text>
                    </div>
                    <Progress
                      percent={knowledgePercent}
                      strokeColor="var(--color-primary)"
                      size="small"
                    />
                  </div>

                  {bot.provision_status !== "ready" && (
                    <Button
                      icon={<ReloadOutlined />}
                      onClick={() => void reprovision()}
                      loading={reprovisioning}
                    >
                      Thiết lập lại bot
                    </Button>
                  )}

                  <div className="t3-knowledge-list">
                    {docs.length ? (
                      docs.map((doc) => {
                        const state = KB_STATUS[doc.status] ?? KB_STATUS.queued;
                        return (
                          <div className="t3-knowledge-row" key={doc.id}>
                            <span className="t3-detail-entity-icon">
                              <BookOutlined />
                            </span>
                            <div>
                              <Typography.Text strong>{doc.title}</Typography.Text>
                              <Typography.Text type="secondary">
                                {nfmt(doc.char_count)} ký tự
                              </Typography.Text>
                            </div>
                            <Tag color={state.color}>{state.label}</Tag>
                          </div>
                        );
                      })
                    ) : (
                      <EmptyState description="Chưa có tài liệu trong kho tri thức." />
                    )}
                  </div>
                </Card>
              </div>
            ),
          },
          {
            key: "telegram",
            label: (
              <span>
                <TelegramIcon /> Telegram
              </span>
            ),
            children: !showTelegramConnectForm ? (
              <Card className="t3-detail-table-card">
                <div className="t3-detail-card-heading">
                  <div>
                    <Typography.Title level={4}>Bot Telegram đã kết nối</Typography.Title>
                    <Typography.Text type="secondary">
                      Các bot Telegram đang sử dụng chatbot để trả lời tin nhắn.
                    </Typography.Text>
                  </div>
                  {!telegramLink && (
                    <Button
                      type="primary"
                      icon={<TelegramIcon />}
                      onClick={() => setShowTelegramConnectForm(true)}
                    >
                      Kết nối Telegram
                    </Button>
                  )}
                </div>
                {!isMobile ? (
                  <Table
                    rowKey="id"
                    dataSource={telegramLink ? [telegramLink] : []}
                    columns={telegramColumns}
                    pagination={false}
                    size="small"
                    locale={{
                      emptyText: (
                        <EmptyState description="Chưa kết nối bot Telegram nào." />
                      ),
                    }}
                  />
                ) : (
                  <div className="t3-detail-mobile-list">
                    {telegramLink ? (
                      <div className="t3-detail-mobile-row">
                        <div className="t3-detail-entity">
                          <span className="t3-detail-entity-icon is-telegram">
                            <TelegramIcon />
                          </span>
                          <div>
                            <Typography.Text strong>
                              {telegramLink.bot_name || "Telegram bot"}
                            </Typography.Text>
                            <Typography.Text type="secondary">
                              {telegramLink.bot_username
                                ? `@${telegramLink.bot_username}`
                                : `ID: ${telegramLink.telegram_bot_id}`}
                            </Typography.Text>
                            <Tag
                              color={
                                telegramLink.status === "connected"
                                  ? "success"
                                  : "error"
                              }
                            >
                              {telegramLink.status === "connected"
                                ? "Đã kết nối"
                                : telegramLink.status}
                            </Tag>
                          </div>
                        </div>
                        <Space size={4}>
                          <Button
                            size="small"
                            icon={<ReloadOutlined />}
                            loading={telegramSaving}
                            onClick={() => void reconnectTelegram()}
                            aria-label="Đăng ký lại webhook Telegram"
                          />
                          <Button
                            size="small"
                            danger
                            icon={<DisconnectOutlined />}
                            disabled={telegramSaving}
                            onClick={disconnectTelegram}
                            aria-label="Ngắt kết nối Telegram"
                          />
                        </Space>
                      </div>
                    ) : (
                      <EmptyState description="Chưa kết nối bot Telegram nào." />
                    )}
                  </div>
                )}
              </Card>
            ) : (
              <Card className="t3-detail-card">
                <div className="t3-detail-card-heading">
                  <div>
                    <Typography.Title level={4}>
                      <TelegramIcon /> Kết nối Telegram
                    </Typography.Title>
                    <Typography.Text type="secondary">
                      Nhập token bot được cấp bởi BotFather để kết nối chatbot.
                    </Typography.Text>
                  </div>
                  <Button
                    icon={<ArrowLeftOutlined />}
                    onClick={() => setShowTelegramConnectForm(false)}
                  >
                    Quay lại
                  </Button>
                </div>

                <Alert
                  className="telegram-guide-alert"
                  type="info"
                  showIcon
                  style={{ marginBottom: 16 }}
                  message="Hướng dẫn kết nối"
                  description={
                    <ul style={{ margin: 0, paddingLeft: 18 }}>
                      <li>
                        Mở <b>@BotFather</b> trên Telegram, tạo bot mới bằng lệnh <b>/newbot</b>.
                      </li>
                      <li>
                        Sao chép <b>token API</b> được cấp và dán vào ô bên dưới để kết nối chatbot.
                      </li>
                      <li>
                        Sau khi kết nối, bot sẽ <b>trả lời tin nhắn</b> từ người dùng Telegram tự động.
                      </li>
                    </ul>
                  }
                />

                <Space
                  direction="vertical"
                  size="middle"
                  className="telegram-connect-form"
                  style={{ width: isMobile ? "100%" : "50%" }}
                >
                  <Input.Password
                    value={telegramToken}
                    onChange={(event) => setTelegramToken(event.target.value)}
                    onPressEnter={() => void connectTelegram()}
                    placeholder="Dán token bot từ BotFather vào đây…"
                    autoComplete="off"
                  />
                  <Button
                    type="primary"
                    icon={<TelegramIcon />}
                    loading={telegramSaving}
                    disabled={!telegramToken.trim()}
                    onClick={() => void connectTelegram()}
                  >
                    Kết nối Telegram
                  </Button>
                </Space>
              </Card>
            ),
          },
          {
            key: "fanpage",
            label: (
              <span>
                <FacebookFilled /> Fanpage
              </span>
            ),
            children: (
              <Card className="t3-detail-table-card">
                <div className="t3-detail-card-heading">
                  <div>
                    <Typography.Title level={4}>Fanpage đã kết nối</Typography.Title>
                    <Typography.Text type="secondary">
                      Các trang đang sử dụng bot để trả lời tin nhắn.
                    </Typography.Text>
                  </div>
                  <Button
                    type="primary"
                    icon={<FacebookFilled />}
                    onClick={() => void connectFacebook()}
                  >
                    Kết nối Fanpage
                  </Button>
                </div>
                {!isMobile ? (
                  <Table
                    rowKey="id"
                    dataSource={fanpages}
                    columns={fanpageColumns}
                    pagination={false}
                    size="small"
                    locale={{
                      emptyText: <EmptyState description="Chưa kết nối Fanpage nào." />,
                    }}
                  />
                ) : (
                  <div className="t3-detail-mobile-list">
                    {fanpages.length ? (
                      fanpages.map((fanpage) => (
                        <div className="t3-detail-mobile-row" key={fanpage.id}>
                          <div className="t3-detail-entity">
                            <span className="t3-detail-entity-icon is-facebook">
                              <FacebookFilled />
                            </span>
                            <div>
                              <Typography.Text strong>
                                {fanpage.fb_page_name || "Fanpage chưa đặt tên"}
                              </Typography.Text>
                              <Typography.Text type="secondary">
                                {fanpage.fb_page_id}
                              </Typography.Text>
                            </div>
                          </div>
                          <Button
                            size="small"
                            danger
                            icon={<DisconnectOutlined />}
                            onClick={() => unlinkFanpage(fanpage)}
                            aria-label="Gỡ Fanpage"
                          />
                        </div>
                      ))
                    ) : (
                      <EmptyState description="Chưa kết nối Fanpage nào." />
                    )}
                  </div>
                )}
              </Card>
            ),
          },
          {
            key: "zalo",
            label: (
              <span>
                <MessageFilled /> Zalo OA
              </span>
            ),
            children: (
              <Card className="t3-detail-table-card">
                <div className="t3-detail-card-heading">
                  <div>
                    <Typography.Title level={4}>Zalo OA đã kết nối</Typography.Title>
                    <Typography.Text type="secondary">
                      Các Official Account đang sử dụng bot để trả lời tin nhắn.
                    </Typography.Text>
                  </div>
                  <Button
                    type="primary"
                    icon={<MessageFilled />}
                    onClick={() => void connectZalo()}
                  >
                    Kết nối Zalo OA
                  </Button>
                </div>
                {!isMobile ? (
                  <Table
                    rowKey="id"
                    dataSource={zaloOas}
                    columns={zaloColumns}
                    pagination={false}
                    size="small"
                    locale={{
                      emptyText: <EmptyState description="Chưa kết nối Zalo OA nào." />,
                    }}
                  />
                ) : (
                  <div className="t3-detail-mobile-list">
                    {zaloOas.length ? (
                      zaloOas.map((oa) => (
                        <div className="t3-detail-mobile-row" key={oa.id}>
                          <div className="t3-detail-entity">
                            <span className="t3-detail-entity-icon is-zalo">
                              <MessageFilled />
                            </span>
                            <div>
                              <Typography.Text strong>
                                {oa.oa_name || "OA chưa đặt tên"}
                              </Typography.Text>
                              <Typography.Text type="secondary">
                                {oa.oa_id}
                              </Typography.Text>
                            </div>
                          </div>
                          <Button
                            size="small"
                            danger
                            icon={<DisconnectOutlined />}
                            onClick={() => unlinkZaloOa(oa)}
                            aria-label="Gỡ Zalo OA"
                          />
                        </div>
                      ))
                    ) : (
                      <EmptyState description="Chưa kết nối Zalo OA nào." />
                    )}
                  </div>
                )}
              </Card>
            ),
          },
          {
            key: "schedule",
            label: (
              <span>
                <ClockCircleOutlined /> Lịch trả lời
              </span>
            ),
            children: <ReplyScheduleCard botId={id} />,
          },
        ].filter((item) => item.key !== "fanpage" && item.key !== "zalo")}
      />
    </div>
  );
}
