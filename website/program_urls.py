from django.urls import path
from . import program_views as views

urlpatterns = [
    path("programs.php", views.program_index, name="legacy-programs"),
    path("programs/", views.program_index, name="programs-home"),
    path("programs/<slug:slug>/", views.program_detail, name="program-detail"),
    path("programs/<slug:program_slug>/<slug:slug>/", views.research_project_detail, name="research-project-detail"),
    path("programs/<slug:program_slug>/<slug:project_slug>/plants/<slug:slug>/", views.plant_detail, name="plant-detail"),
    path("research/plant-images/<int:pk>/", views.plant_image, name="plant-image"),
    path("team/programs/", views.team_programs, name="team-programs"),
    path("team/programs/new/", views.team_program_edit, name="team-program-create"),
    path("team/programs/<int:pk>/edit/", views.team_program_edit, name="team-program-edit"),
    path("team/programs/<int:pk>/preview/", views.team_program_preview, name="team-program-preview"),
    path("team/programs/<int:program_pk>/projects/", views.team_projects, name="team-projects"),
    path("team/programs/<int:program_pk>/projects/new/", views.team_project_edit, name="team-project-create"),
    path("team/research/projects/<int:pk>/", views.team_project_home, name="team-project-home"),
    path("team/research/projects/<int:project_pk>/publish/", views.team_project_publish_all, name="team-project-publish-all"),
    path("team/research/projects/<int:pk>/edit/", views.team_project_edit, name="team-project-edit"),
    path("team/research/projects/<int:pk>/preview/", views.team_project_preview, name="team-project-preview"),
    path("team/research/projects/<int:project_pk>/plants/", views.team_plants, name="team-plants"),
    path("team/research/projects/<int:project_pk>/plants/new/", views.team_plant_edit, name="team-plant-create"),
    path("team/research/plants/<int:pk>/edit/", views.team_plant_edit, name="team-plant-edit"),
    path("team/research/plants/<int:pk>/preview/", views.team_plant_preview, name="team-plant-preview"),
    path("team/research/plants/<int:pk>/review/", views.team_plant_review, name="team-plant-review"),
]
