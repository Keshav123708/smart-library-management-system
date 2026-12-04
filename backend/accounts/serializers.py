from django.contrib.auth import password_validation
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

from .models import Student, User


class StudentProfileSerializer(serializers.ModelSerializer):
    year = serializers.IntegerField(read_only=True)
    semester = serializers.IntegerField(read_only=True)

    class Meta:
        model = Student
        fields = ['roll_no', 'name', 'email', 'branch', 'programme_code',
                  'admission_year', 'year', 'semester', 'is_blocked']
        read_only_fields = fields


class UserSerializer(serializers.ModelSerializer):
    student = serializers.SerializerMethodField()
    display_name = serializers.SerializerMethodField()
    email = serializers.CharField(source='contact_email', read_only=True)

    class Meta:
        model = User
        fields = ['id', 'username', 'display_name', 'role', 'must_change_password', 'student',
                  'notify_email', 'notify_push', 'email']
        read_only_fields = fields

    @extend_schema_field(StudentProfileSerializer(allow_null=True))
    def get_student(self, user):
        student = getattr(user, 'student', None)
        return StudentProfileSerializer(student).data if student else None

    def get_display_name(self, user) -> str:
        student = getattr(user, 'student', None)
        if student:
            return student.name
        return user.get_full_name() or user.username


class LoginSerializer(TokenObtainPairSerializer):
    """Roll-number (or staff username) + password → JWT pair + profile."""

    default_error_messages = {
        'no_active_account': 'Incorrect roll number or password.',
    }

    def validate(self, attrs):
        attrs[self.username_field] = attrs[self.username_field].strip()
        data = super().validate(attrs)
        data['user'] = UserSerializer(self.user).data
        return data

    @classmethod
    def get_token(cls, user):
        token = super().get_token(user)
        token['role'] = user.role
        return token


class PreferencesSerializer(serializers.Serializer):
    notify_email = serializers.BooleanField(required=False)
    notify_push = serializers.BooleanField(required=False)
    email = serializers.EmailField(required=False, allow_blank=True)


class ChangePasswordSerializer(serializers.Serializer):
    current_password = serializers.CharField(write_only=True)
    new_password = serializers.CharField(write_only=True)

    def validate_current_password(self, value):
        if not self.context['request'].user.check_password(value):
            raise serializers.ValidationError('Current password is incorrect.')
        return value

    def validate_new_password(self, value):
        password_validation.validate_password(value, self.context['request'].user)
        return value
