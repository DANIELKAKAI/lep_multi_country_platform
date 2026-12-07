from django.contrib import admin

from .models import Country, CountryConfiguration, District, Program


class CountryConfigurationInline(admin.StackedInline):
    model = CountryConfiguration
    can_delete = False


class DistrictInline(admin.TabularInline):
    model = District
    extra = 0


class ProgramInline(admin.TabularInline):
    model = Program
    extra = 0


@admin.register(Country)
class CountryAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "deployment_mode", "data_region", "is_active")
    list_filter = ("deployment_mode", "is_active")
    search_fields = ("name", "code")
    inlines = [CountryConfigurationInline, DistrictInline, ProgramInline]


@admin.register(District, Program)
class ReferenceDataAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "country", "is_active")
    list_filter = ("country", "is_active")
    search_fields = ("name", "code")
