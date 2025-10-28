import uuid, requests
from rest_framework import viewsets
from django.http import JsonResponse
from django.conf import settings
from rest_framework.permissions import AllowAny  
from .models import Listing, Booking, Payment
from .serializers import ListingSerializer, BookingSerializer


class ListingViewSet(viewsets.ModelViewSet):
    queryset = Listing.objects.all().order_by("-created_at")
    serializer_class = ListingSerializer
    permission_classes = [AllowAny]


class BookingViewSet(viewsets.ModelViewSet):
    queryset = Booking.objects.all().order_by("-created_at")
    serializer_class = BookingSerializer
    permission_classes = [AllowAny]

    def perform_create(self, serializer):
        listing = serializer.validated_data["property"]
        nights = (serializer.validated_data["end_date"] - serializer.validated_data["start_date"]).days
        total_price = nights * listing.price_per_night
        serializer.save(total_price=total_price)

class PaymentViewSet(viewsets.ModelViewSet):
    queryset = Payment.objects.all().order_by("-created_at")
    serializer_class = BookingSerializer
    permission_classes = [AllowAny]

    def perform_create(self, serializer):
        booking = serializer.validated_data["booking"]
        amount = booking.total_price
        payment_status = "Completed"  
        serializer.save(amount=amount, payment_status=payment_status)

def initiate_payment(request):
    if request.method == "POST":
        data = request.POST
        booking_ref = str(uuid.uuid4())
        amount = data.get("amount")
        email = data.get("email")
        first_name = data.get("first_name")
        last_name = data.get("last_name")

        payload = {
            "amount": amount,
            "currency": "ETB",
            "email": email,
            "first_name": first_name,
            "last_name": last_name,
            "tx_ref": booking_ref,
            "callback_url": "https://yourdomain.com/api/verify-payment/",
        }

        headers = {"Authorization": f"Bearer {settings.CHAPA_SECRET_KEY}"}
        response = requests.post(f"{settings.CHAPA_BASE_URL}/transaction/initialize", json=payload, headers=headers)
        res_data = response.json()

        if res_data.get("status") == "success":
            Payment.objects.create(
                booking_reference=booking_ref,
                amount=amount,
                transaction_id=res_data["data"]["tx_ref"],
                status="Pending",
            )
            return JsonResponse({"checkout_url": res_data["data"]["checkout_url"], "booking_ref": booking_ref})
        else:
            return JsonResponse({"error": "Payment initiation failed"}, status=400)

def verify_payment(request):
    booking_ref = request.GET.get("tx_ref")
    headers = {"Authorization": f"Bearer {settings.CHAPA_SECRET_KEY}"}
    response = requests.get(f"{settings.CHAPA_BASE_URL}/transaction/verify/{booking_ref}", headers=headers)
    res_data = response.json()

    try:
        payment = Payment.objects.get(booking_reference=booking_ref)
    except Payment.DoesNotExist:
        return JsonResponse({"error": "Payment not found"}, status=404)

    if res_data.get("status") == "success" and res_data["data"]["status"] == "success":
        payment.status = "Completed"
        payment.save()
        from .tasks import send_payment_confirmation_email
        send_payment_confirmation_email.delay(payment.booking_reference)
        return JsonResponse({"message": "Payment successful", "status": "Completed"})
    else:
        payment.status = "Failed"
        payment.save()
        return JsonResponse({"message": "Payment failed", "status": "Failed"})
