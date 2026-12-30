from django.urls import path
from .views import CheckoutView, MonnifyWebhookView, TransactionHistoryView, VerifyTransactionView, payment_done

urlpatterns = [
    path('checkout/', CheckoutView.as_view(), name='checkout'),
    path('verify/<str:reference>/', VerifyTransactionView.as_view(), name='verify-transaction'),
    path('webhook/monnify/', MonnifyWebhookView.as_view(), name='monnify-webhook'),
    path('done/', payment_done, name='payment-done'),
    path('history/', TransactionHistoryView.as_view(), name='transaction-history'),
]
