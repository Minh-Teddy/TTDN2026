import { useCallback, useEffect, useState } from "react";
import { Button, Card, Space, Tag, Typography } from "antd";
import {
  ArrowLeftOutlined,
  CheckCircleOutlined,
  FacebookFilled,
  LinkOutlined,
} from "@ant-design/icons";
import { useLocation, useNavigate } from "react-router-dom";
import { api } from "../api/client";
import type { FbPageCandidate, FbPagesOut } from "../api/types";
import { toast } from "../lib/toast";
import { EmptyState, PageSkeleton } from "../components/StateViews";

interface FbState {
  session?: string;
  botId?: string;
}

export default function FbConnect() {
  const location = useLocation();
  const navigate = useNavigate();
  const { session, botId } = (location.state as FbState | null) || {};
  const [pages, setPages] = useState<FbPageCandidate[]>([]);
  const [loading, setLoading] = useState(true);
  const [linking, setLinking] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!session || !botId) {
      navigate("/", { replace: true });
      return;
    }
    setLoading(true);
    try {
      const result = await api<FbPagesOut>(
        "GET",
        `/facebook/oauth/pages?session=${session}`,
      );
      setPages(result.pages || []);
    } catch (caught) {
      toast.error((caught as Error).message);
      navigate(`/bots/${botId}`, { replace: true });
    } finally {
      setLoading(false);
    }
  }, [session, botId, navigate]);

  useEffect(() => {
    void load();
  }, [load]);

  const linkPage = async (pageId: string) => {
    setLinking(pageId);
    try {
      await api("POST", "/facebook/oauth/link", {
        session,
        fb_page_id: pageId,
      });
      toast.success("Đã kết nối Fanpage.");
      navigate(`/bots/${botId}`);
    } catch (caught) {
      toast.error((caught as Error).message);
    } finally {
      setLinking(null);
    }
  };

  if (!session || !botId) return null;

  return (
    <div className="t3-facebook-picker-page">
      <div className="t3-page-heading">
        <div>
          <Typography.Title level={3}>Chọn Fanpage</Typography.Title>
          <Typography.Text type="secondary">
            Chọn trang Facebook sẽ được bot phụ trách trả lời tin nhắn.
          </Typography.Text>
        </div>
        <Button
          icon={<ArrowLeftOutlined />}
          onClick={() => navigate(`/bots/${botId}`)}
        >
          Quay lại
        </Button>
      </div>

      <Card className="t3-facebook-picker-card">
        <div className="t3-facebook-picker-heading">
          <span>
            <FacebookFilled />
          </span>
          <div>
            <Typography.Title level={4}>Fanpage của bạn</Typography.Title>
            <Typography.Text type="secondary">
              {pages.length} trang được tìm thấy từ tài khoản Facebook.
            </Typography.Text>
          </div>
        </div>

        {loading ? (
          <div className="t3-facebook-picker-loading">
            <PageSkeleton rows={4} />
          </div>
        ) : pages.length ? (
          <div className="t3-facebook-page-list">
            {pages.map((page) => (
              <article className="t3-facebook-page-row" key={page.id}>
                <span className="t3-detail-entity-icon is-facebook">
                  <FacebookFilled />
                </span>
                <div>
                  <Typography.Text strong>{page.name}</Typography.Text>
                  <Typography.Text type="secondary">{page.id}</Typography.Text>
                </div>
                {page.already_linked ? (
                  <Tag icon={<CheckCircleOutlined />} color="success">
                    Đã kết nối
                  </Tag>
                ) : (
                  <Button
                    type="primary"
                    icon={<LinkOutlined />}
                    loading={linking === page.id}
                    onClick={() => void linkPage(page.id)}
                  >
                    Kết nối
                  </Button>
                )}
              </article>
            ))}
          </div>
        ) : (
          <EmptyState description="Không có Fanpage nào để kết nối." />
        )}

        <Space className="t3-facebook-picker-footer">
          <Button onClick={() => navigate(`/bots/${botId}`)}>Bỏ qua</Button>
        </Space>
      </Card>
    </div>
  );
}
