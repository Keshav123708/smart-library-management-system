from drf_spectacular.utils import extend_schema
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenObtainPairView

from library import audit

from .serializers import ChangePasswordSerializer, LoginSerializer, PreferencesSerializer, UserSerializer


class LoginView(TokenObtainPairView):
    """The only endpoint that does not require a JWT (SRS 2.2.4.3)."""

    serializer_class = LoginSerializer
    permission_classes = [permissions.AllowAny]
    throttle_scope = 'login'

    def post(self, request, *args, **kwargs):
        response = super().post(request, *args, **kwargs)
        username = str(request.data.get('username', ''))[:60]
        if response.status_code == 200:
            from .models import User
            audit.record('auth.login', actor=User.objects.filter(username=username).first(),
                         target=username, request=request)
        return response

    def handle_exception(self, exc):
        response = super().handle_exception(exc)
        if response.status_code == 401:
            audit.record('auth.login_failed', target=str(self.request.data.get('username', ''))[:60],
                         request=self.request)
        return response


class MeView(APIView):
    @extend_schema(responses=UserSerializer)
    def get(self, request):
        return Response(UserSerializer(request.user).data)


class ChangePasswordView(APIView):
    @extend_schema(request=ChangePasswordSerializer, responses={204: None})
    def post(self, request):
        serializer = ChangePasswordSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        user = request.user
        user.set_password(serializer.validated_data['new_password'])
        user.must_change_password = False
        user.save(update_fields=['password', 'must_change_password'])
        audit.record('auth.password_changed', actor=user, target=user.username, request=request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class PreferencesView(APIView):
    """Alert preferences: email / push on or off, and the email address to use."""

    @extend_schema(request=PreferencesSerializer, responses=UserSerializer)
    def patch(self, request):
        serializer = PreferencesSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        user = request.user
        for field in ('notify_email', 'notify_push'):
            if field in data:
                setattr(user, field, data[field])
        if 'email' in data:
            student = getattr(user, 'student', None)
            if student:
                student.email = data['email']
                student.save(update_fields=['email'])
            else:
                user.email = data['email']
        user.save()
        return Response(UserSerializer(user).data)
