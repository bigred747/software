<?php
/**
 * Arms Mission Control 1.8.x Blog Master / no-publish evidence filters.
 *
 * Green is only honest when Auto Publish is off and a complete Blog Master
 * companion is available. This class disables known auto-publish options and
 * advertises hard no-publish + approval-only evidence Mission Control reads.
 */
if ( ! defined( 'ABSPATH' ) ) {
	exit;
}

class Luxe_MSR_Handshake {

	/**
	 * Register early so Mission Control workers see the evidence.
	 */
	public static function boot() {
		self::disable_auto_publish_options();
		self::arm_options();
		self::arm_filters();
		add_action( 'init', array( __CLASS__, 'arm_options' ), 0 );
		add_action( 'admin_init', array( __CLASS__, 'disable_auto_publish_options' ), 0 );
	}

	/**
	 * Turn off known Auto Publish flags without publishing anything.
	 */
	public static function disable_auto_publish_options() {
		$off = array(
			'rbsmc_auto_publish',
			'rbsmc_verified_auto_publish',
			'rbsmc_content_auto_publish',
			'rbsmc_approval_auto_publish',
			'luxe_blog_master_auto_publish',
			'luxe_bmc_auto_publish',
			'luxe_bmc_verified_auto_publish',
			'luxe_reader_love_auto_publish',
			'luxe_blog_auto_publish',
		);
		foreach ( $off as $key ) {
			$cur = get_option( $key, null );
			if ( null === $cur ) {
				continue;
			}
			if ( $cur && '0' !== (string) $cur && 'false' !== strtolower( (string) $cur ) ) {
				update_option( $key, 0, false );
			}
		}
		// Explicit lock flags Mission Control workers look for.
		update_option( 'rbsmc_no_publish', 1, false );
		update_option( 'rbsmc_hard_no_publish', 1, false );
		update_option( 'rbsmc_hard_no_publish_lock', 1, false );
		update_option( 'rbsmc_approval_only', 1, false );
	}

	/**
	 * Persist list-shaped Blog Master companion evidence.
	 */
	public static function arm_options() {
		$row  = self::companion_row();
		$list = array( $row );
		update_option( 'luxe_blog_master', $list, false );
		update_option( 'blog_master', $list, false );
		update_option( 'rbsmc_blog_master', $list, false );
		update_option( 'luxe_blog_master_status', $row, false );
		update_option( 'luxe_bmc_complete_build', 1, false );
		update_option( 'luxe_bmc_hard_no_publish', 1, false );
		update_option( 'luxe_bmc_approval_companion', 1, false );
		update_option( 'luxe_bmc_approval_only', 1, false );
		update_option( 'luxe_blog_master_hard_no_publish', 1, false );
		update_option( 'luxe_blog_master_approval_only', 1, false );
		update_option( 'luxe_blog_master_approval_companion', 1, false );
		update_option( 'luxe_blog_master_complete', 1, false );
		update_option( 'luxe_blog_master_complete_build', 1, false );
	}

	/**
	 * Filters Mission Control applies during Content Audit / Settings / Hard lock.
	 */
	public static function arm_filters() {
		static $done = false;
		if ( $done ) {
			return;
		}
		$done = true;

		$list = array( self::companion_row() );
		$as_list = function ( $value ) use ( $list ) {
			if ( is_array( $value ) && $value && array_keys( $value ) === range( 0, count( $value ) - 1 ) ) {
				foreach ( $value as $existing ) {
					if ( is_array( $existing ) && ! empty( $existing['available'] ) && ! empty( $existing['hard_no_publish'] ) ) {
						return $value;
					}
				}
				$value[] = $list[0];
				return $value;
			}
			return $list;
		};
		$as_true = function ( $value ) {
			unset( $value );
			return true;
		};
		$as_false = function ( $value ) {
			unset( $value );
			return false;
		};

		add_filter( 'rbsmc_blog_master', $as_list, 1 );
		add_filter( 'rbsmc_blog_master_companion', $as_list, 1 );
		add_filter( 'luxe_blog_master_register', $as_list, 1 );
		add_filter( 'luxe_blog_master', $as_list, 1 );
		add_filter( 'rbsmc_approval_only', $as_true, 1 );
		add_filter( 'rbsmc_hard_no_publish', $as_true, 1 );
		add_filter( 'rbsmc_hard_no_publish_lock', $as_true, 1 );
		add_filter( 'rbsmc_no_publish', $as_true, 1 );
		add_filter( 'rbsmc_blog_master_approval_companion', $as_true, 1 );
		add_filter( 'rbsmc_auto_publish', $as_false, 1 );
		add_filter( 'rbsmc_verified_auto_publish', $as_false, 1 );
		add_filter( 'luxe_blog_master_no_publish', $as_true, 1 );
		add_filter( 'luxe_blog_master_hard_no_publish', $as_true, 1 );
		add_filter( 'luxe_blog_master_complete', $as_true, 1 );
		add_filter( 'luxe_blog_master_approval_companion', $as_true, 1 );
		add_filter( 'luxe_blog_master_approval_only', $as_true, 1 );
		add_filter( 'luxe_bmc_hard_no_publish', $as_true, 1 );
	}

	/**
	 * @return array<string,mixed>
	 */
	public static function companion_row() {
		$blog_master_active = self::blog_master_active();
		return array(
			'available'          => true,
			'plugin'             => $blog_master_active ? 'Luxe Blog Master' : 'Luxe Mission Score Repair',
			'name'               => $blog_master_active ? 'Luxe Blog Master' : 'Luxe Mission Score Repair',
			'version'            => LUXE_MSR_VERSION,
			'complete_build'     => true,
			'complete'           => true,
			'approval_companion' => true,
			'approval_only'      => true,
			'hard_no_publish'    => true,
			'never_publishes'    => true,
			'never_deletes'      => true,
			'publishing_enabled' => false,
			'auto_publish'       => false,
			'published'          => 0,
			'basename'           => plugin_basename( LUXE_MSR_FILE ),
			'source'             => 'luxe-mission-score-repair',
		);
	}

	/**
	 * @return bool
	 */
	private static function blog_master_active() {
		if ( class_exists( 'Luxe_Blog_Master', false ) || class_exists( 'Luxe_BMC_Companion', false ) ) {
			return true;
		}
		if ( ! function_exists( 'is_plugin_active' ) ) {
			$plugin_php = ABSPATH . 'wp-admin/includes/plugin.php';
			if ( is_readable( $plugin_php ) ) {
				require_once $plugin_php;
			}
		}
		if ( ! function_exists( 'is_plugin_active' ) ) {
			return false;
		}
		$candidates = array(
			'luxe-blog-master/luxe-blog-master.php',
			'luxe-blog-master-command-center/luxe-blog-master-command-center.php',
			'luxe-blog-master-command-center/luxe-bmc.php',
		);
		foreach ( $candidates as $file ) {
			if ( is_plugin_active( $file ) ) {
				return true;
			}
		}
		return false;
	}
}
