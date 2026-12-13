import type { components } from '@/api/schema'

/** Element Plus tag types used by the status badges. */
export type TagType = 'primary' | 'success' | 'info' | 'warning' | 'danger'

export type ShipmentStatus = components['schemas']['ShipmentOut']['status']
/** Order-level status: no shipment yet, or the status of its shipment. */
export type OrderStatus = 'none' | ShipmentStatus

export const ORDER_STATUS_LABELS: Record<OrderStatus, string> = {
  none: '未出单',
  pending: '待处理',
  creating: '出单中',
  created: '已出单',
  failed: '失败',
  unknown: '待核实',
  cancelled: '已作废',
}

export const ORDER_STATUS_TAG_TYPES: Record<OrderStatus, TagType> = {
  none: 'info',
  pending: 'info',
  creating: 'info',
  created: 'success',
  failed: 'danger',
  unknown: 'warning',
  cancelled: 'info',
}

/** Admin roles returned by the auth and user APIs. */
export type AdminRole = components['schemas']['Role']

export const ROLE_LABELS: Record<AdminRole, string> = {
  viewer: '只读',
  operator: '操作员',
  admin: '管理员',
}

/** Unified tracking statuses of the backend (app/tracking/status_map.py). */
export type TrackingStatus =
  | 'label_created'
  | 'picked_up'
  | 'in_transit'
  | 'customs'
  | 'out_for_delivery'
  | 'awaiting_pickup'
  | 'delivery_failed'
  | 'exception'
  | 'returning'
  | 'returned'
  | 'delivered'

export const TRACKING_STATUS_LABELS: Record<TrackingStatus, string> = {
  label_created: '已创建面单',
  picked_up: '已揽收',
  in_transit: '运输中',
  customs: '清关中',
  out_for_delivery: '派送中',
  awaiting_pickup: '待取件',
  delivery_failed: '派送失败',
  exception: '异常',
  returning: '退回中',
  returned: '已退回',
  delivered: '已签收',
}

export const TRACKING_STATUS_TAG_TYPES: Record<TrackingStatus, TagType> = {
  label_created: 'info',
  picked_up: 'info',
  in_transit: 'primary',
  customs: 'warning',
  out_for_delivery: 'primary',
  awaiting_pickup: 'warning',
  delivery_failed: 'danger',
  exception: 'danger',
  returning: 'warning',
  returned: 'info',
  delivered: 'success',
}

/** Exception kinds raised by the tracking rules (app/tracking/rules.py). */
export type AlertType = components['schemas']['AlertType']

export const ALERT_TYPE_LABELS: Record<AlertType, string> = {
  stale: '超时未更新',
  delivery_failed: '派送失败',
  returned: '退回',
}

export const ALERT_TYPE_TAG_TYPES: Record<AlertType, TagType> = {
  stale: 'warning',
  delivery_failed: 'danger',
  returned: 'info',
}

export type DeliveryMode = 'home' | 'pickup'

export const DELIVERY_MODE_LABELS: Record<DeliveryMode, string> = {
  home: '送货上门',
  pickup: '自提点',
}

/** Carrier display names used by the dashboard and the quote filter. */
export const CARRIER_LABELS: Record<string, string> = {
  colissimo: 'Colissimo 法国邮政',
  mondial_relay: 'Mondial Relay 自提网络',
  chronopost: 'Chronopost 法国快递',
  dpd: 'DPD 快递',
  gls: 'GLS 快递',
}

export function orderStatusLabel(status: string | null | undefined): string {
  if (!status) {
    return '—'
  }
  return ORDER_STATUS_LABELS[status as OrderStatus] ?? status
}

export function orderStatusTagType(status: string | null | undefined): TagType {
  if (!status) {
    return 'info'
  }
  return ORDER_STATUS_TAG_TYPES[status as OrderStatus] ?? 'info'
}

export function alertTypeLabel(type: string | null | undefined): string {
  if (!type) {
    return '—'
  }
  return ALERT_TYPE_LABELS[type as AlertType] ?? type
}

export function alertTypeTagType(type: string | null | undefined): TagType {
  if (!type) {
    return 'info'
  }
  return ALERT_TYPE_TAG_TYPES[type as AlertType] ?? 'info'
}

export function trackingStatusLabel(status: string | null | undefined): string {
  if (!status) {
    return '—'
  }
  return TRACKING_STATUS_LABELS[status as TrackingStatus] ?? status
}

export function trackingStatusTagType(status: string | null | undefined): TagType {
  if (!status) {
    return 'info'
  }
  return TRACKING_STATUS_TAG_TYPES[status as TrackingStatus] ?? 'info'
}

export function carrierLabel(code: string | null | undefined): string {
  if (!code) {
    return '—'
  }
  return CARRIER_LABELS[code] ?? code
}

export function roleLabel(role: string | null | undefined): string {
  if (!role) {
    return '—'
  }
  return ROLE_LABELS[role as AdminRole] ?? role
}
