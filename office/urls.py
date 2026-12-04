from django.views.generic import RedirectView
from django.urls import path
from . import views, api

app_name = "office"

urlpatterns = [
    path("", views.demo_office, name="demo"),
    path("greek/", views.demo_office, name="greek_order"),
    path("operations/", views.operations_panel, name="operations"),
    path("console/", views.system_console, name="system_console"),
    path("documents/", views.document_editor, name="document_editor"),
    path("employee-documents/", views.employee_documents, name="employee_documents"),
    path("photo/<int:pk>/", views.public_photo, name="photo"),
    path("mms-crop/<path:rel_path>/", views.public_mms_crop, name="mms_crop"),
    path("api/config/", api.api_toggle_detection_mode, name="api_config"),
    path("api/queue/enqueue/", api.api_enqueue_photo, name="api_enqueue"),
    path("api/queue/process-next/", api.api_process_next_in_queue, name="api_process_next"),
    path("api/queue/reset/", api.api_reset_queue, name="api_reset_queue"),
    path("api/analyze/", api.api_analyze_images, name="api_analyze"),
    path("api/diff-engine/", api.api_run_diff_engine, name="api_diff"),
    path("api/latest-notifications/", api.api_latest_notifications, name="api_latest_notifications"),
    path("api/detect-chaos/", api.api_detect_chaos, name="api_detect_chaos"),
    path("api/pile/scan/", api.api_scan_pile, name="api_scan_pile"),
    path("zones/", RedirectView.as_view(url="/omnipost-portal/office/cockpit/", permanent=False), name="list_shelves"),
    path("zones/<int:shelf_id>/", views.edit_shelf_zones, name="edit_shelf_zones"),
    path("api/zones/save/", views.save_zone, name="save_zone"),
    path("api/zones/<int:zone_id>/delete/", views.delete_zone, name="delete_zone"),
    path("cockpit/", views.operator_cockpit, name="operator_cockpit"),
    path("cockpit/<int:shelf_id>/", views.operator_cockpit, name="operator_cockpit_shelf"),
    path("api/cockpit/<int:shelf_id>/tick/", api.api_cockpit_tick, name="api_cockpit_tick"),
    path("api/cockpit/save-polygon/", api.api_cockpit_save_polygon, name="api_cockpit_save_polygon"),
    path("api/cockpit/<int:shelf_id>/save-calibration/", api.api_cockpit_save_calibration, name="api_cockpit_save_calibration"),
    path("api/cockpit/<int:shelf_id>/update-camera/", api.api_cockpit_update_camera, name="api_cockpit_update_camera"),
    path("api/cockpit/<int:shelf_id>/rotate/", api.api_cockpit_rotate_frame, name="api_cockpit_rotate_frame"),
    path("mobile-cam/", views.mobile_camera_view, name="mobile_cam"),
    path('live-frame.jpg', views.live_frame_jpg, name='live_frame_jpg'),
    path("api/exam/trigger/", api.api_trigger_examination, name="api_trigger_exam"),
    path("api/zones/save-polygon/", api.api_save_zone, name="api_save_zone"),
]
