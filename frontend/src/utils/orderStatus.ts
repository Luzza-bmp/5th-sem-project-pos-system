export function getOrderStatusBadgeClass(status: string): string {
  switch (status) {
    case "paid":
      return "badge-success";
    case "cancelled":
    case "voided":
    case "refunded":
      return "badge-danger";
    case "pending":
    case "pending_payment":
    case "partially_paid":
      return "badge-warning";
    default:
      return "badge-neutral";
  }
}
