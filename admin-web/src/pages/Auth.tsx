import { LockOutlined, MailOutlined, PhoneOutlined, RobotOutlined, UserOutlined } from "@ant-design/icons";
import { Button, Card, Form, Input, Segmented, Typography, message } from "antd";
import { useState } from "react";
import { useAuth } from "../auth/AuthContext";

export default function AuthPage() {
  const { login, register } = useAuth();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [loading, setLoading] = useState(false);

  async function submit(values: { email: string; password: string; name?: string; phone?: string }) {
    setLoading(true);
    try {
      if (mode === "login") await login(values.email, values.password);
      else await register(values.email, values.password, values.name || "Khách hàng", values.phone || "");
    } catch (error) {
      message.error((error as Error).message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="auth-page">
      <section className="auth-intro">
        <div className="logo"><RobotOutlined /></div>
        <Typography.Title>RAG Chatbot</Typography.Title>
        <Typography.Paragraph>
          Demo đồ án nhỏ: thêm kiến thức, đặt câu hỏi và xem AI tìm nguồn trước khi phản hồi.
        </Typography.Paragraph>
        <div className="feature-list"><span>Đăng nhập an toàn</span><span>RAG cục bộ</span><span>LLM OpenAI</span></div>
      </section>
      <Card className="auth-card">
        <Typography.Title level={2}>{mode === "login" ? "Đăng nhập" : "Tạo tài khoản"}</Typography.Title>
        <Typography.Text type="secondary">Bắt đầu trải nghiệm chatbot của bạn.</Typography.Text>
        <Segmented block value={mode} onChange={(value) => setMode(value as typeof mode)} options={[
          { label: "Đăng nhập", value: "login" }, { label: "Đăng ký", value: "register" },
        ]} />
        <Form layout="vertical" onFinish={submit} requiredMark={false}>
          {mode === "register" && <Form.Item name="name" label="Họ và tên" rules={[{ required: true }]}>
            <Input size="large" prefix={<UserOutlined />} />
          </Form.Item>}
          {mode === "register" && <Form.Item name="phone" label="Số điện thoại" rules={[{ required: true }, { pattern: /^(0|\+84)\d{9,10}$/, message: "Số điện thoại chưa hợp lệ" }]}>
            <Input size="large" prefix={<PhoneOutlined />} />
          </Form.Item>}
          <Form.Item name="email" label="Email" rules={[{ required: true, type: "email", message: "Email chưa hợp lệ" }]}>
            <Input size="large" prefix={<MailOutlined />} autoComplete="email" />
          </Form.Item>
          <Form.Item name="password" label="Mật khẩu" rules={[{ required: true, min: 6, message: "Tối thiểu 6 ký tự" }]}>
            <Input.Password size="large" prefix={<LockOutlined />} autoComplete={mode === "login" ? "current-password" : "new-password"} />
          </Form.Item>
          <Button type="primary" size="large" htmlType="submit" block loading={loading}>
            {mode === "login" ? "Đăng nhập" : "Đăng ký"}
          </Button>
        </Form>
      </Card>
    </main>
  );
}
