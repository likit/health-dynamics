"""Refresh derived analytics after a completed source import."""


def rebuild_analytics():
    from analytics.trajectory import rebuild_trajectories
    from analytics.trajectory_archetypes import rebuild_archetypes
    from analytics.markov_forecast import rebuild_population_forecasts
    from analytics.data_quality import rebuild_data_quality

    return {
        "trajectories": rebuild_trajectories(),
        "archetypes": rebuild_archetypes(),
        "forecasts": rebuild_population_forecasts(),
        "data_quality": rebuild_data_quality(),
    }
