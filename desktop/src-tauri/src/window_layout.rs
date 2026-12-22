/// Maximum client area stays compact. Leave room for title bar and desktop
/// chrome on small VM consoles, and avoid imposing an off-screen minimum.
pub fn initial_size(monitor_width: f64, monitor_height: f64) -> (f64, f64) {
    fn axis(available: f64, preferred: f64, margin: f64) -> f64 {
        if !available.is_finite() || available <= 0.0 {
            return preferred;
        }
        preferred.min((available - margin.min(available * 0.15)).floor().max(1.0))
    }
    (axis(monitor_width, 750.0, 48.0), axis(monitor_height, 550.0, 80.0))
}

#[cfg(test)]
mod tests {
    use super::initial_size;

    #[test]
    fn normal_vm_and_hidpi_dimensions() {
        assert_eq!(initial_size(1920.0, 1080.0), (750.0, 550.0));
        assert_eq!(initial_size(1024.0, 768.0), (750.0, 550.0));
        assert_eq!(initial_size(800.0, 600.0), (750.0, 520.0));
        assert_eq!(initial_size(640.0, 480.0), (592.0, 408.0));
    }

    #[test]
    fn anomalous_and_extremely_small_reports_never_panic() {
        assert_eq!(initial_size(f64::NAN, 0.0), (750.0, 550.0));
        assert_eq!(initial_size(400.0, 300.0), (352.0, 255.0));
    }
}
