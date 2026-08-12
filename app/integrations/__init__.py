"""
app/integrations

Lớp tích hợp (Anti-Corruption Layer) nối chatbot với các hệ thống nguồn (CRM/ERP/POS).
Mô hình Connector Catalog: dev viết adapter, admin bật/tắt, tenant chọn 1 provider.
Xem KE_HOACH_TICH_HOP_CRM.md.

Public:
- schemas: canonical model (Product, InventoryItem, OrderInfo)
- base.Connector: interface mọi adapter tuân theo
- registry.get_connector_class / available_keys
- service.build_connector: dựng adapter từ một CrmConnection
"""
