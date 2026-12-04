from django.urls import path

from . import views

urlpatterns = [
    path('seat-map/', views.SeatMapView.as_view(), name='seat-map'),
    path('bookings/', views.BookingListCreateView.as_view(), name='bookings'),
    path('bookings/current/', views.CurrentBookingView.as_view(), name='booking-current'),
    path('bookings/<int:pk>/cancel/', views.CancelBookingView.as_view(), name='booking-cancel'),
    path('books/', views.BookListView.as_view(), name='books'),
    path('books/mine/', views.MyBooksView.as_view(), name='books-mine'),
    path('waitlist/', views.WaitlistView.as_view(), name='waitlist'),
    path('waitlist/<int:pk>/', views.WaitlistLeaveView.as_view(), name='waitlist-leave'),
    path('notifications/', views.NotificationListView.as_view(), name='notifications'),
    path('notifications/read-all/', views.NotificationReadAllView.as_view(), name='notifications-read'),
    path('gate/scan/', views.GateScanView.as_view(), name='gate-scan'),
    path('admin/dashboard/', views.AdminDashboardView.as_view(), name='admin-dashboard'),
    path('admin/seats/<str:seat_id>/release/', views.AdminSeatReleaseView.as_view(),
         name='admin-seat-release'),
    path('admin/seats/<str:seat_id>/', views.AdminSeatUpdateView.as_view(), name='admin-seat-update'),
    path('forecast/', views.ForecastView.as_view(), name='forecast'),
    path('admin/forecast/train/', views.ForecastTrainView.as_view(), name='forecast-train'),
    path('push/key/', views.PushKeyView.as_view(), name='push-key'),
    path('push/subscriptions/', views.PushSubscribeView.as_view(), name='push-subscriptions'),
    path('push/test/', views.PushTestView.as_view(), name='push-test'),
    path('admin/reports/<str:name>', views.ReportView.as_view(), name='report'),
    path('health/', views.HealthView.as_view(), name='health'),
]
