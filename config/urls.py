from django.conf import settings
from django.conf.urls.static import static
from django.contrib.auth import views as auth_views
from django.urls import include, path
from django.http import HttpResponse
from website import views
from website.homepage_views import team_homepage_toggle
from website.workspace_views import team_section
from website.admin import site


def private_plant_uploads(request, path):
    """Prevent the DEBUG media server bypassing reviewed image visibility."""
    return HttpResponse(status=404)

urlpatterns = [
    path("admin/", site.urls),
    path("", include("website.donation_urls")),
    path("", include("website.program_urls")),
    path("media/research/plants/<path:path>", private_plant_uploads),
    path("", views.page, name="home"),
    path("robots.txt", views.robots),
    path("sitemap.xml", views.sitemap),
    path("api/hero/", views.hero_slides, name="hero-slides"),
    path("api/publications.php", views.publications_api),
    path("api/opportunities.php", views.opportunities_api),
    path("api/survey.php", views.survey_submit),
    path("publication.php", views.publication),
    path("opportunity.php", views.opportunity),
    path("publications/<slug:slug>/", views.publication, name="publication-detail"),
    path("opportunities/<slug:slug>/", views.opportunity, name="opportunity-detail"),
    path("founder-story.php", views.founder_story),
    path("founder-story/", views.founder_story, name="founder-story"),
    path("views/About/who-we-are.php", views.page, {"name": "about", "section": "who-we-are"}, name="legacy-who-we-are"),
    path("views/About/governing-board.php", views.page, {"name": "about", "section": "governing-board"}, name="legacy-governing-board"),
    path("views/About/our-team.php", views.page, {"name": "about", "section": "our-team"}, name="legacy-our-team"),
    path("views/About/contact-us.php", views.page, {"name": "about", "section": "contact-us"}, name="legacy-contact-us"),
    path("views/About/founder-story.php", views.founder_story, name="legacy-founder-story"),
    path("contact.php", views.contact),
    path("contact/send/", views.contact, name="contact-submit"),
    path("newsletter.php", views.newsletter),
    path("survey.php", views.survey),
    path("survey/", views.survey, name="survey"),
    path("team/login/", views.TeamLoginView.as_view(), name="login"),
    path("team/logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("team/password/", auth_views.PasswordChangeView.as_view(template_name="team/password.html", success_url="/team/"), name="password-change"),
    path("team/", views.team_dashboard, name="team-dashboard"),
    path("team/sections/<slug:section>/", team_section, name="team-section"),
    path("team/homepage/<slug:kind>/<int:pk>/toggle/", team_homepage_toggle, name="team-homepage-toggle"),
    path("team/<slug:kind>/new/", views.team_edit, name="team-create"),
    path("team/<slug:kind>/<int:pk>/", views.team_edit, name="team-edit"),
]
for name in ["index", "about", "programs", "publications", "events", "partner"]:
    urlpatterns.append(path(f"{name}.php", views.page, {"name": name}))
    if name != "index":
        urlpatterns.append(path(f"{name}/", views.page, {"name": name}, name=name))
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
