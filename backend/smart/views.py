from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from library import audit
from library.models import Seat
from library.permissions import IsLibraryAdmin, IsStudent
from library.serializers import BookSerializer

from . import assistant, booksearch, brief, insights, llm, recommender, triage
from .models import ChatMessage, IssueReport


# --------------------------------------------------------------------------
# Assistant (chatbot)
# --------------------------------------------------------------------------
class ChatSerializer(serializers.Serializer):
    message = serializers.CharField(max_length=assistant.MAX_MESSAGE_CHARS, trim_whitespace=True)


class AssistantChatView(APIView):
    throttle_scope = 'assistant'

    @extend_schema(request=ChatSerializer, responses=inline_serializer('ChatReply', fields={
        'id': serializers.IntegerField(), 'reply': serializers.CharField(),
        'actions': serializers.ListField(), 'tools': serializers.ListField(),
        'mode': serializers.CharField(), 'model': serializers.CharField(allow_null=True),
        'suggestions': serializers.ListField()}))
    def post(self, request):
        serializer = ChatSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(assistant.respond(request.user, serializer.validated_data['message']))


class AssistantHistoryView(APIView):
    @extend_schema(responses=inline_serializer('ChatHistory', fields={
        'ai_enabled': serializers.BooleanField(), 'messages': serializers.ListField(),
        'suggestions': serializers.ListField()}))
    def get(self, request):
        items = list(ChatMessage.objects.filter(user=request.user).order_by('-created_at', '-id')[:40])
        role = 'admin' if request.user.is_library_admin else (
            'student' if hasattr(request.user, 'student') else 'gate')
        return Response({
            'ai_enabled': llm.is_enabled(),
            'messages': [{'id': m.id, 'role': m.role, 'content': m.content, 'meta': m.meta,
                          'created_at': m.created_at.isoformat()} for m in reversed(items)],
            'suggestions': assistant.SUGGESTIONS.get(role, []),
        })

    @extend_schema(request=None, responses={204: None})
    def delete(self, request):
        ChatMessage.objects.filter(user=request.user).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


# --------------------------------------------------------------------------
# Seat recommendations
# --------------------------------------------------------------------------
class RecommendSeatsView(APIView):
    @extend_schema(parameters=[OpenApiParameter('zone', str), OpenApiParameter('amenities', str),
                               OpenApiParameter('q', str, description='Free-text preferences')],
                   responses=inline_serializer('SeatRecommendations', fields={
                       'recommendations': serializers.ListField(), 'free_matching': serializers.IntegerField()}))
    def get(self, request):
        params = request.query_params
        zone = params.get('zone') or None
        amenities = [a for a in params.get('amenities', '').split(',') if a]
        if params.get('q'):
            pz, pa = recommender.parse_preferences(params['q'])
            zone = zone or pz
            amenities += [a for a in pa if a not in amenities]
        student = getattr(request.user, 'student', None)
        return Response(recommender.recommend(student, zone=zone, amenities=amenities, count=3))


# --------------------------------------------------------------------------
# Smart book search
# --------------------------------------------------------------------------
class BookSearchView(APIView):
    @extend_schema(parameters=[OpenApiParameter('q', str, required=True)],
                   responses=inline_serializer('BookSearch', fields={'results': serializers.ListField()}))
    def get(self, request):
        query = (request.query_params.get('q') or '').strip()[:200]
        student = getattr(request.user, 'student', None)
        results = booksearch.search(query, limit=10)
        return Response({'query': query, 'results': [
            {**BookSerializer(book).data, 'score': score, 'matched_topics': topics,
             'in_your_semester': bool(student and book.semester == student.semester)}
            for book, score, topics in results]})


class SimilarBooksView(APIView):
    @extend_schema(responses=inline_serializer('SimilarBooks', fields={'results': serializers.ListField()}))
    def get(self, request, pk):
        return Response({'results': [{**BookSerializer(book).data, 'score': score}
                                     for book, score in booksearch.similar(pk)]})


# --------------------------------------------------------------------------
# Study insights
# --------------------------------------------------------------------------
class InsightsView(APIView):
    permission_classes = [IsStudent]

    @extend_schema(responses=inline_serializer('Insights', fields={
        'totals': serializers.DictField(), 'streak': serializers.DictField(),
        'weekly': serializers.ListField(), 'badges': serializers.ListField()}))
    def get(self, request):
        return Response(insights.student_insights(request.user.student))


class StudyTipView(APIView):
    permission_classes = [IsStudent]
    throttle_scope = 'ai'

    @extend_schema(parameters=[OpenApiParameter('refresh', bool)],
                   responses=inline_serializer('StudyTip', fields={
                       'tip': serializers.CharField(), 'source': serializers.CharField()}))
    def get(self, request):
        refresh = request.query_params.get('refresh') in ('1', 'true')
        return Response(insights.study_tip(request.user.student, refresh=refresh))


# --------------------------------------------------------------------------
# Admin AI brief
# --------------------------------------------------------------------------
class AdminBriefView(APIView):
    permission_classes = [IsLibraryAdmin]
    throttle_scope = 'ai'

    @extend_schema(parameters=[OpenApiParameter('refresh', bool)],
                   responses=inline_serializer('AdminBrief', fields={
                       'headline': serializers.CharField(), 'insights': serializers.ListField(),
                       'actions': serializers.ListField(), 'source': serializers.CharField()}))
    def get(self, request):
        refresh = request.query_params.get('refresh') in ('1', 'true')
        return Response(brief.admin_brief(refresh=refresh))


# --------------------------------------------------------------------------
# Issue reports
# --------------------------------------------------------------------------
class IssueSerializer(serializers.ModelSerializer):
    reporter_name = serializers.SerializerMethodField()
    category_label = serializers.CharField(source='get_category_display', read_only=True)
    seat_active = serializers.SerializerMethodField()

    class Meta:
        model = IssueReport
        fields = ['id', 'seat', 'text', 'category', 'category_label', 'priority', 'summary',
                  'suggested_action', 'triaged_by', 'status', 'created_at', 'resolved_at',
                  'resolution_note', 'reporter_name', 'seat_active']

    def get_reporter_name(self, obj):
        if not self.context.get('admin') or obj.reporter is None:
            return None
        student = getattr(obj.reporter, 'student', None)
        return f'{student.name} ({student.roll_no})' if student else obj.reporter.username

    def get_seat_active(self, obj):
        return obj.seat.is_active if obj.seat_id else None


class NewIssueSerializer(serializers.Serializer):
    text = serializers.CharField(min_length=5, max_length=1000)
    seat_id = serializers.CharField(required=False, allow_blank=True, max_length=10)


class IssueListView(APIView):
    @extend_schema(parameters=[OpenApiParameter('status', str)], responses=IssueSerializer(many=True))
    def get(self, request):
        admin = request.user.is_library_admin
        items = IssueReport.objects.select_related('reporter__student', 'seat')
        if not admin:
            items = items.filter(reporter=request.user)
        state = request.query_params.get('status')
        if state == 'open':
            items = items.exclude(status=IssueReport.Status.RESOLVED)
        elif state in IssueReport.Status.values:
            items = items.filter(status=state)
        return Response(IssueSerializer(items[:100], many=True, context={'admin': admin}).data)

    def get_throttles(self):
        self.throttle_scope = 'issues' if self.request.method == 'POST' else None
        return super().get_throttles()

    @extend_schema(request=NewIssueSerializer, responses={201: IssueSerializer})
    def post(self, request):
        serializer = NewIssueSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        seat = None
        seat_id = (serializer.validated_data.get('seat_id') or '').strip().upper()
        if seat_id:
            seat = Seat.objects.filter(pk=seat_id).first()
            if seat is None:
                return Response({'seat_id': [f'Seat {seat_id} does not exist.']},
                                status=status.HTTP_400_BAD_REQUEST)
        issue = triage.file_issue(request.user, serializer.validated_data['text'].strip(), seat)
        audit.record('issue.reported', target=f'issue {issue.pk}',
                     details={'category': issue.category, 'priority': issue.priority, 'seat': seat_id},
                     request=request)
        return Response(IssueSerializer(issue).data, status=status.HTTP_201_CREATED)


class IssueUpdateSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=IssueReport.Status.choices, required=False)
    priority = serializers.ChoiceField(choices=IssueReport.Priority.choices, required=False)
    resolution_note = serializers.CharField(required=False, allow_blank=True, max_length=300)


class IssueDetailView(APIView):
    permission_classes = [IsLibraryAdmin]

    @extend_schema(request=IssueUpdateSerializer, responses=IssueSerializer)
    def patch(self, request, pk):
        issue = get_object_or_404(IssueReport, pk=pk)
        serializer = IssueUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        for field in ('status', 'priority', 'resolution_note'):
            if field in data:
                setattr(issue, field, data[field])
        if data.get('status') == IssueReport.Status.RESOLVED:
            issue.resolved_at = timezone.now()
            issue.resolved_by = request.user
            if issue.reporter:
                from library.notifications import notify

                notify(issue.reporter, 'Your issue report was resolved',
                       f'Thanks for reporting: {issue.summary or issue.text[:80]}'
                       + (f' — {issue.resolution_note}' if issue.resolution_note else ''),
                       kind='success', url='/report')
        issue.save()
        audit.record('issue.updated', target=f'issue {issue.pk}', details=dict(data), request=request)
        return Response(IssueSerializer(issue, context={'admin': True}).data)
