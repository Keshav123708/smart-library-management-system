from rest_framework.permissions import BasePermission


class IsStudent(BasePermission):
    message = 'Only student accounts can do this.'

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated
                    and hasattr(request.user, 'student'))


class CanScan(BasePermission):
    message = 'Only gate staff or library administrators can scan QR codes.'

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and request.user.can_scan)


class IsLibraryAdmin(BasePermission):
    message = 'Library administrator access required.'

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated
                    and request.user.is_library_admin)
