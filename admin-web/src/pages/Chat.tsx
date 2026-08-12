import { DeleteOutlined, LogoutOutlined, PlusOutlined, RobotOutlined, SendOutlined } from "@ant-design/icons";
import { Button, Card, Empty, Form, Input, List, Modal, Space, Tag, Typography, message } from "antd";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import { useAuth } from "../auth/AuthContext";

type Document = { id: number; title: string; content: string; created_at: string };
type Source = { title: string; content: string };
type ChatMessage = { role: "user" | "assistant"; content: string; sources?: Source[]; demo?: boolean };

export default function ChatPage() {
  const { me, logout } = useAuth();
  const [documents, setDocuments] = useState<Document[]>([]);
  const [messages, setMessages] = useState<ChatMessage[]>([
    { role: "assistant", content: "Xin chào! Hãy thêm tài liệu rồi đặt câu hỏi để bắt đầu." },
  ]);
  const [open, setOpen] = useState(false);
  const [sending, setSending] = useState(false);
  const [form] = Form.useForm();

  const loadDocuments = () => api<Document[]>("GET", "/knowledge").then(setDocuments).catch((e) => message.error(e.message));
  useEffect(() => { void loadDocuments(); }, []);

  async function addDocument(values: { title: string; content: string }) {
    await api("POST", "/knowledge", values);
    form.resetFields(); setOpen(false); await loadDocuments(); message.success("Đã thêm tài liệu");
  }

  async function removeDocument(id: number) {
    await api("DELETE", `/knowledge/${id}`); await loadDocuments();
  }

  async function send(values: { message: string }) {
    const question = values.message.trim();
    if (!question) return;
    setMessages((current) => [...current, { role: "user", content: question }]);
    form.setFieldValue("message", ""); setSending(true);
    try {
      const result = await api<{ answer: string; sources: Source[]; demo_mode: boolean }>("POST", "/chat", { message: question });
      setMessages((current) => [...current, { role: "assistant", content: result.answer, sources: result.sources, demo: result.demo_mode }]);
    } catch (error) { message.error((error as Error).message); }
    finally { setSending(false); }
  }

  return (
    <div className="app-shell">
      <header><Space><div className="small-logo"><RobotOutlined /></div><div><b>RAG Chatbot</b><small>Demo đồ án sinh viên</small></div></Space>
        <Space><span className="user-name">{me?.name}</span><Button icon={<LogoutOutlined />} onClick={logout}>Đăng xuất</Button></Space>
      </header>
      <main className="workspace">
        <Card className="knowledge-panel" title="Kho kiến thức" extra={<Button type="primary" icon={<PlusOutlined />} onClick={() => setOpen(true)}>Thêm</Button>}>
          <Typography.Paragraph type="secondary">Tài liệu được chia đoạn và tìm theo độ liên quan khi bạn hỏi.</Typography.Paragraph>
          {documents.length === 0 ? <Empty description="Chưa có tài liệu" image={Empty.PRESENTED_IMAGE_SIMPLE} /> :
            <List dataSource={documents} renderItem={(doc) => <List.Item actions={[<Button danger type="text" icon={<DeleteOutlined />} onClick={() => removeDocument(doc.id)} />]}>
              <List.Item.Meta title={doc.title} description={`${doc.content.slice(0, 90)}${doc.content.length > 90 ? "…" : ""}`} />
            </List.Item>} />}
        </Card>
        <Card className="chat-panel" bodyStyle={{ padding: 0 }}>
          <div className="chat-heading"><div><b>Trợ lý AI</b><small>RAG + LLM</small></div><Tag color="green">Sẵn sàng</Tag></div>
          <div className="messages">{messages.map((item, index) => <div key={index} className={`message ${item.role}`}>
            <div className="bubble">{item.content}{item.demo && <Tag color="gold">Chế độ demo</Tag>}</div>
            {item.sources && item.sources.length > 0 && <details><summary>{item.sources.length} đoạn tham khảo</summary>{item.sources.map((source, i) => <p key={i}><b>{source.title}:</b> {source.content}</p>)}</details>}
          </div>)}</div>
          <Form form={form} onFinish={send} className="composer"><Form.Item name="message" noStyle><Input.TextArea autoSize={{ minRows: 1, maxRows: 4 }} placeholder="Nhập câu hỏi về tài liệu..." onPressEnter={(event) => { if (!event.shiftKey) { event.preventDefault(); form.submit(); } }} /></Form.Item>
            <Button type="primary" htmlType="submit" icon={<SendOutlined />} loading={sending}>Gửi</Button></Form>
        </Card>
      </main>
      <Modal title="Thêm tài liệu kiến thức" open={open} onCancel={() => setOpen(false)} footer={null} destroyOnClose>
        <Form layout="vertical" onFinish={addDocument}><Form.Item name="title" label="Tên tài liệu" rules={[{ required: true }]}><Input placeholder="Ví dụ: Thông tin tuyển sinh" /></Form.Item>
          <Form.Item name="content" label="Nội dung" rules={[{ required: true, min: 10 }]}><Input.TextArea rows={10} placeholder="Dán nội dung dùng để chatbot trả lời..." /></Form.Item>
          <Button type="primary" htmlType="submit" block>Lưu vào kho kiến thức</Button></Form>
      </Modal>
    </div>
  );
}
